# SPDX-License-Identifier: MIT
"""FreeCAD command and integration layer."""

from __future__ import annotations

from datetime import datetime
import os
import shutil
import tempfile
from typing import Any, List, Optional, Sequence, Tuple

try:
    import FreeCAD
except ImportError:  # pragma: no cover - headless non-FreeCAD tests
    FreeCAD = None  # type: ignore[assignment]

try:
    import FreeCADGui
except ImportError:  # pragma: no cover - headless non-FreeCAD tests
    FreeCADGui = None  # type: ignore[assignment]

from ._log import log_ignored
from .model import TemplateModel
from .svg_reader import load_template_for_path
from .svg_writer import to_svg
from .units import UnitPreferences


_MOD_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_ICON_PATH = os.path.join(_MOD_ROOT, "Resources", "Icons", "SheetTemplatizor.svg")

PREF_GROUP = "User parameter:BaseApp/Preferences/Mod/SheetTemplatizor"
PREF_LAST_TEMPLATE_DIR = "LastTemplateDir"
PREF_UNIT_SYSTEM = "UnitSystem"
PREF_METRIC_UNIT = "MetricUnit"
PREF_IMPERIAL_MODE = "ImperialMode"


def _param_get(group: str):
    if FreeCAD is None or not hasattr(FreeCAD, "ParamGet"):
        return None
    try:
        return FreeCAD.ParamGet(group)
    except Exception:
        return None


def _normalize_dir(path_or_dir: str) -> str:
    if not path_or_dir:
        return ""
    cleaned = os.path.normpath(path_or_dir.strip())
    if os.path.isfile(cleaned) or os.path.splitext(cleaned)[1].lower() in (".svg", ".json"):
        cleaned = os.path.dirname(cleaned)
    return cleaned


def set_last_template_dir(path_or_dir: str) -> str:
    """Persist the last template folder used in FreeCAD user preferences."""
    directory = _normalize_dir(path_or_dir)
    if not directory:
        return ""
    params = _param_get(PREF_GROUP)
    if params is not None:
        params.SetString(PREF_LAST_TEMPLATE_DIR, directory)
    return directory


def get_unit_preferences() -> UnitPreferences:
    """Load persisted unit preferences from FreeCAD user parameters."""
    prefs = UnitPreferences()
    params = _param_get(PREF_GROUP)
    if params is not None:
        system = params.GetString(PREF_UNIT_SYSTEM, prefs.system)
        metric_unit = params.GetString(PREF_METRIC_UNIT, prefs.metric_unit)
        imperial_mode = params.GetString(PREF_IMPERIAL_MODE, prefs.imperial_mode)
        if system in ("Metric", "Imperial"):
            prefs.system = system
        if metric_unit in ("mm", "cm"):
            prefs.metric_unit = metric_unit
        if imperial_mode in ("decimal", "fractional"):
            prefs.imperial_mode = imperial_mode
    return prefs


def set_unit_preferences(prefs: UnitPreferences) -> None:
    """Persist unit preferences in FreeCAD user parameters."""
    params = _param_get(PREF_GROUP)
    if params is not None:
        params.SetString(PREF_UNIT_SYSTEM, prefs.system)
        params.SetString(PREF_METRIC_UNIT, prefs.metric_unit)
        params.SetString(PREF_IMPERIAL_MODE, prefs.imperial_mode)


def get_last_template_dir(document: Any = None) -> str:
    """Return the last template folder used, falling back through TechDraw defaults."""
    candidates: List[str] = []

    st_params = _param_get(PREF_GROUP)
    if st_params is not None:
        candidates.append(st_params.GetString(PREF_LAST_TEMPLATE_DIR, ""))

    td_params = _param_get("User parameter:BaseApp/Preferences/Mod/TechDraw/Files")
    if td_params is not None:
        candidates.append(td_params.GetString("TemplateDir", ""))
        tpl_file = td_params.GetString("TemplateFile", "")
        if tpl_file:
            candidates.append(os.path.dirname(tpl_file))

    if document is not None:
        for page in list_document_sheets(document):
            raw_path = get_sheet_template_path(page, include_cached=False)
            if raw_path:
                candidates.append(os.path.dirname(raw_path))

    gen_params = _param_get("User parameter:BaseApp/Preferences/General")
    if gen_params is not None:
        candidates.append(gen_params.GetString("FileOpenSavePath", ""))

    if FreeCAD is not None and hasattr(FreeCAD, "getResourceDir"):
        try:
            candidates.append(os.path.join(FreeCAD.getResourceDir(), "Mod", "TechDraw", "Templates"))
        except Exception as exc:
            log_ignored("locating FreeCAD's template folder", exc)

    for candidate in candidates:
        directory = _normalize_dir(candidate)
        if directory and os.path.isdir(directory):
            return directory

    return os.path.expanduser("~")


def list_document_sheets(document: Any) -> List[Any]:
    """Return all TechDraw::DrawPage objects in a document."""
    if document is None or not hasattr(document, "Objects"):
        return []
    return [obj for obj in document.Objects if getattr(obj, "TypeId", "") == "TechDraw::DrawPage"]


def resolve_page_from_object(obj: Any) -> Optional[Any]:
    """Resolve a TechDraw::DrawPage from a selected page or its DrawSVGTemplate child."""
    if obj is None:
        return None
    type_id = getattr(obj, "TypeId", "")
    if type_id == "TechDraw::DrawPage":
        return obj
    if type_id in ("TechDraw::DrawSVGTemplate", "TechDraw::DrawTemplate"):
        for parent in getattr(obj, "InList", []) or []:
            if getattr(parent, "TypeId", "") == "TechDraw::DrawPage":
                return parent
    return None


def get_selected_sheets(selection: Optional[Sequence[Any]] = None) -> List[Any]:
    """Return unique TechDraw::DrawPage objects from the current (or supplied) tree selection."""
    if selection is None:
        if FreeCADGui is None or not hasattr(FreeCADGui, "Selection"):
            return []
        try:
            selection = FreeCADGui.Selection.getSelection()
        except Exception:
            selection = []

    pages: List[Any] = []
    seen = set()
    for obj in selection or []:
        page = resolve_page_from_object(obj)
        if page is None:
            continue
        key = (getattr(getattr(page, "Document", None), "Name", ""), getattr(page, "Name", id(page)))
        if key not in seen:
            seen.add(key)
            pages.append(page)
    return pages


def get_sheet_template_path(page: Any, include_cached: bool = True) -> str:
    """Return the SVG template file path associated with a TechDraw::DrawPage."""
    if page is None:
        return ""
    template = getattr(page, "Template", None)
    if template is None:
        return ""
    raw_path = getattr(template, "Template", "") or ""
    if raw_path and os.path.isfile(raw_path):
        return raw_path
    if include_cached:
        cached_path = getattr(template, "PageResult", "") or ""
        if cached_path and os.path.isfile(cached_path):
            return cached_path
    return raw_path


def is_path_writable(path: str) -> bool:
    """Return True if path is outside FreeCAD's read-only resource directory and writable."""
    if not path:
        return False
    norm = os.path.abspath(path)
    if FreeCAD is not None and hasattr(FreeCAD, "getResourceDir"):
        try:
            res_dir = os.path.abspath(FreeCAD.getResourceDir())
            if os.path.commonpath([norm, res_dir]) == res_dir:
                return False
        except ValueError:
            pass
    parent = os.path.dirname(norm) or "."
    if os.path.exists(norm):
        return os.access(norm, os.W_OK)
    probe = parent
    while probe and not os.path.exists(probe):
        next_probe = os.path.dirname(probe)
        if next_probe == probe:
            break
        probe = next_probe
    return bool(probe) and os.access(probe, os.W_OK)


def load_sheet_template(page: Any) -> Tuple[TemplateModel, Optional[str], List[str]]:
    """Load a sheet's template into a TemplateModel, returning (model, svg_path, warnings)."""
    raw_path = get_sheet_template_path(page, include_cached=False)
    load_path = get_sheet_template_path(page, include_cached=True)

    if raw_path and os.path.isfile(raw_path):
        set_last_template_dir(raw_path)

    if load_path and os.path.isfile(load_path):
        result = load_template_for_path(load_path)
        effective_path = raw_path if (raw_path and os.path.isfile(raw_path)) else None
        return result.model, effective_path, result.warnings

    # Fallback when sheet has no template file on disk yet
    template = getattr(page, "Template", None)
    width = 297.0
    height = 210.0
    if template is not None:
        try:
            w = float(getattr(template, "Width", 0.0))
            h = float(getattr(template, "Height", 0.0))
            if w > 0 and h > 0:
                width, height = w, h
        except (TypeError, ValueError):
            pass
    name = getattr(page, "Label", None) or getattr(page, "Name", None) or "Untitled template"
    orientation = "landscape" if width >= height else "portrait"
    return TemplateModel(name=name, width=width, height=height, orientation=orientation), None, []


def _atomic_write_text(path: str, content: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".sheettemplatizor_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def backup_path(path: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{path}.{stamp}.bak"


def save_template(model: TemplateModel, path: str, create_backup: bool = True) -> str:
    """Save sidecar JSON and SVG atomically (with backup on overwrite) and remember folder."""
    base, ext = os.path.splitext(path)
    svg_path = path if ext.lower() == ".svg" else base + ".svg"
    json_path = os.path.splitext(svg_path)[0] + ".sheettemplate.json"

    parent = os.path.dirname(os.path.abspath(svg_path))
    os.makedirs(parent, exist_ok=True)

    if create_backup and os.path.isfile(svg_path):
        shutil.copy2(svg_path, backup_path(svg_path))

    import json

    _atomic_write_text(json_path, json.dumps(model.to_dict(), indent=2))
    _atomic_write_text(svg_path, to_svg(model))
    set_last_template_dir(svg_path)
    return svg_path


def save_as_new(model: TemplateModel, path: str) -> str:
    """Write JSON source alongside the SVG and return the SVG path."""
    return save_template(model, path, create_backup=False)


def _same_path(path_a: str, path_b: str) -> bool:
    if not path_a or not path_b:
        return False
    try:
        return os.path.normcase(os.path.abspath(path_a)) == os.path.normcase(os.path.abspath(path_b))
    except OSError:
        return path_a == path_b


def model_field_states(model: TemplateModel) -> dict:
    """Return {field_label: (default_text, autofill)} for every editable field in the model."""
    states = {}
    for item in model.items:
        if item.kind == "text" and item.field_id:
            label = model.field_label_for_item(item)
            if label:
                states[label] = (item.text or "", model.field_autofill_for_item(item) or "")
    return states


def changed_field_keys(original_states: dict, current_states: dict) -> set:
    """Return field labels whose default text or autofill setting changed."""
    changed = set()
    for label, state in current_states.items():
        if label not in original_states or original_states[label] != state:
            changed.add(label)
    return changed


def _touch_and_refresh_gui(obj: Any) -> None:
    if obj is None:
        return
    if hasattr(obj, "touch"):
        try:
            obj.touch()
        except Exception as exc:
            log_ignored("marking object for recompute", exc)
    vo = getattr(obj, "ViewObject", None)
    if vo is not None and hasattr(vo, "update"):
        try:
            vo.update()
        except Exception as exc:
            log_ignored("refreshing object display", exc)


def _update_page_template(
    document: Any,
    page: Any,
    svg_path: str,
    original_field_states: Optional[dict] = None,
    reset_field_keys: Optional[Sequence[str]] = None,
) -> bool:
    template = getattr(page, "Template", None)
    if template is None and document is not None and hasattr(document, "addObject"):
        template = document.addObject("TechDraw::DrawSVGTemplate", f"{getattr(page, 'Name', 'Page')}_Template")
        page.Template = template
    if template is None or not hasattr(template, "Template"):
        return False

    previous_texts = dict(getattr(template, "EditableTexts", {}) or {})
    reset_set = set(reset_field_keys or ())

    # FreeCAD's DrawSVGTemplate caches PageResult and ignores assigning the same file path;
    # clearing Template first forces a full reload from disk and refreshes EditableTexts.
    existing_path = getattr(template, "Template", "") or ""
    if existing_path and _same_path(existing_path, svg_path):
        try:
            template.Template = ""
        except Exception as exc:
            log_ignored("clearing cached template path", exc)
    template.Template = svg_path

    # Preserve sheet-customized editable text values for fields that were NOT edited in
    # SheetTemplatizor; fields whose text or autofill changed keep the freshly loaded SVG value.
    if previous_texts and hasattr(template, "EditableTexts"):
        current_texts = dict(getattr(template, "EditableTexts", {}) or {})
        merged = dict(current_texts)
        changed = False
        for key, prev_val in previous_texts.items():
            if key not in current_texts or key in reset_set:
                continue
            if original_field_states is not None and key in original_field_states:
                orig_text, orig_autofill = original_field_states[key]
                if prev_val == orig_text or orig_autofill:
                    continue
            if merged.get(key) != prev_val:
                merged[key] = prev_val
                changed = True
        if changed:
            try:
                template.EditableTexts = merged
            except Exception as exc:
                log_ignored("restoring sheet-specific field values", exc)

    _touch_and_refresh_gui(template)
    _touch_and_refresh_gui(page)
    return True


def refresh_matching_pages(
    document: Any,
    svg_path: str,
    target_page: Any = None,
    original_field_states: Optional[dict] = None,
    reset_field_keys: Optional[Sequence[str]] = None,
) -> int:
    """Force-reload every TechDraw sheet in document that references svg_path."""
    if document is None or not svg_path:
        return 0
    pages_to_refresh: List[Any] = []
    seen = set()
    for page in list_document_sheets(document):
        raw = get_sheet_template_path(page, include_cached=False)
        is_match = _same_path(raw, svg_path)
        is_target_unset = target_page is not None and page is target_page and not raw
        if is_match or is_target_unset:
            key = getattr(page, "Name", id(page))
            if key not in seen:
                seen.add(key)
                pages_to_refresh.append(page)

    updated = 0
    for page in pages_to_refresh:
        if _update_page_template(
            document,
            page,
            svg_path,
            original_field_states=original_field_states,
            reset_field_keys=reset_field_keys,
        ):
            updated += 1

    if updated > 0 and hasattr(document, "recompute"):
        document.recompute()
        for page in pages_to_refresh:
            _touch_and_refresh_gui(getattr(page, "Template", None))
            _touch_and_refresh_gui(page)
    return updated


def apply_to_document(
    model: TemplateModel,
    document: Any,
    target_page: Any = None,
    template_path: Optional[str] = None,
    original_field_states: Optional[dict] = None,
    reset_field_keys: Optional[Sequence[str]] = None,
) -> int:
    """Update TechDraw template object(s) in one document and return the updated count."""
    if document is None:
        return 0

    if target_page is not None and target_page.Document is not document:
        raise ValueError("The target sheet belongs to a different document.")

    if template_path and is_path_writable(template_path):
        svg_path = save_template(model, template_path, create_backup=True)
    else:
        with tempfile.NamedTemporaryFile(suffix=".svg", delete=False) as stream:
            stream.write(to_svg(model).encode("utf-8"))
            svg_path = stream.name

    pages = [target_page] if target_page is not None else list_document_sheets(document)
    # Also reload any other pages in the same document that already point to this saved file.
    if target_page is not None:
        seen = {getattr(target_page, "Name", id(target_page))}
        for page in list_document_sheets(document):
            key = getattr(page, "Name", id(page))
            if key not in seen and _same_path(get_sheet_template_path(page, include_cached=False), svg_path):
                seen.add(key)
                pages.append(page)

    updated = 0
    for page in pages:
        if _update_page_template(
            document,
            page,
            svg_path,
            original_field_states=original_field_states,
            reset_field_keys=reset_field_keys,
        ):
            updated += 1

    if hasattr(document, "recompute"):
        document.recompute()
    for page in pages:
        _touch_and_refresh_gui(getattr(page, "Template", None))
        _touch_and_refresh_gui(page)
    return updated


class OpenEditorCommand:
    def __init__(self):
        self._dialog = None

    def GetResources(self):
        return {
            "Pixmap": _ICON_PATH,
            "MenuText": "Open Template Editor",
            "ToolTip": "Edit the selected TechDraw sheet's template, choose a sheet, or create a new template",
        }

    def IsActive(self):
        return True

    def _open_editor(
        self,
        parent: Any,
        document: Any,
        model: TemplateModel,
        target_page: Any = None,
        template_path: Optional[str] = None,
        import_warnings: Optional[List[str]] = None,
    ) -> None:
        from .ui import TemplateEditor

        self._dialog = TemplateEditor(
            parent,
            document=document,
            model=model,
            target_page=target_page,
            template_path=template_path,
            import_warnings=import_warnings,
        )
        self._dialog.show()

    @staticmethod
    def _load_or_report(parent, page):
        """Load a sheet's template, or tell the user why it can't be opened and return None."""
        try:
            return load_sheet_template(page)
        except (OSError, SyntaxError, ValueError) as exc:  # ParseError is a SyntaxError
            from .ui import QtWidgets

            QtWidgets.QMessageBox.warning(
                parent,
                "SheetTemplatizor",
                f"The template for sheet '{getattr(page, 'Label', page)}' could not be opened.\n\n{exc}",
            )
            return None

    def Activated(self):
        from .ui import NewTemplateDialog, SheetSelectionDialog, _dialog_exec

        parent = FreeCADGui.getMainWindow() if FreeCADGui is not None else None
        document = FreeCAD.ActiveDocument if FreeCAD is not None else None

        selected_sheets = get_selected_sheets()
        if len(selected_sheets) == 1:
            page = selected_sheets[0]
            loaded = self._load_or_report(parent, page)
            if loaded is None:
                return
            model, template_path, warnings = loaded
            self._open_editor(
                parent,
                page.Document,
                model=model,
                target_page=page,
                template_path=template_path,
                import_warnings=warnings,
            )
            return

        sheets = list_document_sheets(document)
        while True:
            selector = SheetSelectionDialog(
                parent,
                sheets=sheets,
                preselected=selected_sheets,
                has_document=document is not None,
            )
            if not _dialog_exec(selector):
                return

            if selector.action == "open_sheet" and selector.selected_page is not None:
                page = selector.selected_page
                loaded = self._load_or_report(parent, page)
                if loaded is None:
                    continue
                model, template_path, warnings = loaded
                self._open_editor(
                    parent,
                    page.Document,
                    model=model,
                    target_page=page,
                    template_path=template_path,
                    import_warnings=warnings,
                )
                return

            if selector.action == "create_new":
                creator = NewTemplateDialog(parent, default_dir=get_last_template_dir(document))
                if not _dialog_exec(creator):
                    continue
                model = TemplateModel(
                    name=creator.template_name,
                    width=creator.page_width,
                    height=creator.page_height,
                    orientation=creator.orientation,
                )
                try:
                    svg_path = save_template(model, creator.template_path, create_backup=False)
                except OSError as exc:
                    from .ui import QtWidgets

                    QtWidgets.QMessageBox.critical(
                        parent,
                        "Failed to Create Template",
                        f"Could not save template to:\n{creator.template_path}\n\n{exc}",
                    )
                    continue
                self._open_editor(
                    parent,
                    document,
                    model=model,
                    target_page=None,
                    template_path=svg_path,
                )
                return


def register_commands():
    if FreeCADGui is not None and "SheetTemplatizor_OpenEditor" not in FreeCADGui.listCommands():
        FreeCADGui.addCommand("SheetTemplatizor_OpenEditor", OpenEditorCommand())

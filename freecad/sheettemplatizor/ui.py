# SPDX-License-Identifier: MIT
"""Native Qt editor and startup dialogs for SheetTemplatizor."""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide import QtCore, QtGui, QtWidgets

from .canvas import TemplateCanvas
from .model import (
    AUTOFILL_KEYS,
    LINE_STYLES,
    TemplateItem,
    TemplateModel,
    dash_pattern_mm,
    parse_dasharray_mm,
)
from .units import (
    UnitPreferences,
    default_grid_index,
    display_to_mm,
    format_length,
    grid_presets,
    mm_to_display,
    nudge_steps_mm,
    parse_length,
)


_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*]')

PAGE_PRESETS = [
    ("A4 Landscape", 297.0, 210.0),
    ("A3 Landscape", 420.0, 297.0),
    ("A4 Portrait", 210.0, 297.0),
    ("ANSI A Landscape (11 x 8.5 in)", 279.4, 215.9),
    ("ANSI B Landscape (17 x 11 in)", 431.8, 279.4),
    ("ANSI C Landscape (22 x 17 in)", 558.8, 431.8),
    ("ANSI D Landscape (34 x 22 in)", 863.6, 558.8),
    ("Arch E Landscape (48 x 36 in)", 1219.2, 914.4),
    ("Custom", 297.0, 210.0),
]

# Spreadsheet column indices (internal item IDs are stored in UserRole, never displayed)
COL_TYPE = 0
COL_TEXT = 1
COL_FIELD = 2
COL_X = 3
COL_Y = 4
COL_W_X2_R = 5
COL_H_Y2 = 6
COL_FONT_SIZE = 7
COL_FONT = 8
COL_WEIGHT = 9
COL_FONT_STYLE = 10
COL_ALIGN = 11
COL_ROTATION = 12
COL_STROKE = 13
COL_LINE_STYLE = 14
COL_COLOR = 15

COLUMN_HEADERS = [
    "Type",
    "Text",
    "Field Name",
    "X",
    "Y",
    "W / X2 / R",
    "H / Y2",
    "Font Size",
    "Font",
    "Weight",
    "Style",
    "Align",
    "Rotation",
    "Thickness",
    "Line Style",
    "Color",
]

_UNIT_PRESETS = [
    ("Metric (mm)", "Metric", "mm", "decimal"),
    ("Metric (cm)", "Metric", "cm", "decimal"),
    ("Imperial (dec)", "Imperial", "mm", "decimal"),
    ("Imperial (frac)", "Imperial", "mm", "fractional"),
]

_COMMON_FONTS = [
    "sans-serif",
    "serif",
    "monospace",
    "DejaVu Sans",
    "Arial",
    "Calibri",
    "Liberation Sans",
    "Tahoma",
    "Verdana",
    "Times New Roman",
    "Courier New",
    "osifont",
]

_TYPE_FILTERS = [
    ("All Elements", "all"),
    ("Text & Fields", "text"),
    ("Editable Fields Only", "fields"),
    ("Rectangles", "rectangle"),
    ("Lines", "line"),
    ("Polylines", "polyline"),
    ("Circles", "circle"),
]


def _unit_preset_index(prefs: UnitPreferences) -> int:
    for idx, (_, system, metric_unit, imp_mode) in enumerate(_UNIT_PRESETS):
        if system == prefs.system:
            if system == "Metric" and metric_unit == prefs.metric_unit:
                return idx
            if system == "Imperial" and imp_mode == prefs.imperial_mode:
                return idx
    return 0


def _apply_unit_preset(prefs: UnitPreferences, index: int) -> None:
    if 0 <= index < len(_UNIT_PRESETS):
        _, system, metric_unit, imp_mode = _UNIT_PRESETS[index]
        prefs.system = system
        prefs.metric_unit = metric_unit
        prefs.imperial_mode = imp_mode


def _preset_display_label(name: str, w_mm: float, h_mm: float, prefs: UnitPreferences) -> str:
    if name == "Custom":
        return "Custom"
    base = name.split(" (")[0]
    return f"{base} ({format_length(w_mm, prefs)} x {format_length(h_mm, prefs)})"


def _make_color_icon(color_str: str) -> QtGui.QIcon:
    color = QtGui.QColor(color_str or "#000000")
    if not color.isValid():
        color = QtGui.QColor("#000000")
    pixmap = QtGui.QPixmap(12, 12)
    pixmap.fill(color)
    painter = QtGui.QPainter(pixmap)
    painter.setPen(QtGui.QPen(QtGui.QColor("#666666"), 1))
    painter.drawRect(0, 0, 11, 11)
    painter.end()
    return QtGui.QIcon(pixmap)


def _style_color_button(button: QtWidgets.QPushButton, color_str: str) -> None:
    color = QtGui.QColor(color_str or "#000000")
    if not color.isValid():
        color = QtGui.QColor("#000000")
    luminance = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
    fg = "#000000" if luminance > 140 else "#ffffff"
    button.setText(color.name())
    button.setStyleSheet(
        f"QPushButton {{ background-color: {color.name()}; color: {fg}; "
        f"border: 1px solid #666666; padding: 2px 8px; min-width: 72px; }}"
    )


def _populate_font_combo(combo: QtWidgets.QComboBox) -> None:
    combo.setEditable(True)
    combo.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
    existing = set()
    for name in _COMMON_FONTS:
        if name not in existing:
            combo.addItem(name)
            existing.add(name)
    try:
        families = QtGui.QFontDatabase.families()
    except TypeError:
        families = QtGui.QFontDatabase().families()
    for family in sorted(families):
        if family not in existing:
            combo.addItem(family)
            existing.add(family)


def _dialog_exec(dialog: QtWidgets.QDialog) -> int:
    if hasattr(dialog, "exec"):
        return dialog.exec()
    return dialog.exec_()


def _sheet_display_text(page: Any) -> str:
    label = getattr(page, "Label", None) or getattr(page, "Name", "Sheet")
    template = getattr(page, "Template", None)
    raw_path = getattr(template, "Template", "") if template is not None else ""
    if raw_path:
        return f"{label}  —  {os.path.basename(raw_path)}"
    return f"{label}  —  (no template)"


class _ChoiceDelegate(QtWidgets.QStyledItemDelegate):
    """Inline combo-box editor for constrained text columns (Weight, Align)."""

    def __init__(self, choices: Sequence[str], parent: Optional[QtCore.QObject] = None):
        super().__init__(parent)
        self._choices = list(choices)

    def createEditor(self, parent, option, index):
        combo = QtWidgets.QComboBox(parent)
        combo.addItems(self._choices)
        return combo

    def setEditorData(self, editor, index):
        current = str(index.data(QtCore.Qt.EditRole) or "")
        pos = editor.findText(current)
        if pos >= 0:
            editor.setCurrentIndex(pos)

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), QtCore.Qt.EditRole)


class SheetSelectionDialog(QtWidgets.QDialog):
    """Prompt the user to pick an existing TechDraw sheet or create a new template."""

    def __init__(
        self,
        parent: Optional[QtWidgets.QWidget] = None,
        sheets: Sequence[Any] = (),
        preselected: Sequence[Any] = (),
        has_document: bool = True,
    ):
        super().__init__(parent)
        self._sheets = list(sheets)
        self.action: Optional[str] = None
        self.selected_page: Any = None

        self.setWindowTitle("SheetTemplatizor - Select Sheet")
        self.resize(460, 320)

        layout = QtWidgets.QVBoxLayout(self)

        if self._sheets:
            prompt = "Select a TechDraw sheet to edit its template, or create a new template:"
        elif has_document:
            prompt = "No TechDraw sheets exist in the active document. You can create a new template below:"
        else:
            prompt = "No active FreeCAD document is open. You can still create a new template below:"

        header = QtWidgets.QLabel(prompt)
        header.setWordWrap(True)
        layout.addWidget(header)

        self.sheet_list = QtWidgets.QListWidget()
        preselected_names = {getattr(p, "Name", id(p)) for p in preselected}
        initial_row = 0
        for idx, page in enumerate(self._sheets):
            item = QtWidgets.QListWidgetItem(_sheet_display_text(page))
            item.setData(QtCore.Qt.UserRole, page)
            tpl = getattr(page, "Template", None)
            raw_path = getattr(tpl, "Template", "") if tpl is not None else ""
            if raw_path:
                item.setToolTip(raw_path)
            self.sheet_list.addItem(item)
            if getattr(page, "Name", id(page)) in preselected_names:
                initial_row = idx

        self.sheet_list.setEnabled(bool(self._sheets))
        self.sheet_list.itemDoubleClicked.connect(self._on_open_sheet)
        self.sheet_list.currentRowChanged.connect(self._update_buttons)
        layout.addWidget(self.sheet_list)

        buttons = QtWidgets.QHBoxLayout()
        self.create_button = QtWidgets.QPushButton("Create a New Template...")
        self.create_button.clicked.connect(self._on_create_new)
        buttons.addWidget(self.create_button)

        buttons.addStretch()

        self.open_button = QtWidgets.QPushButton("Open Selected Sheet")
        self.open_button.clicked.connect(self._on_open_sheet)
        buttons.addWidget(self.open_button)

        cancel_button = QtWidgets.QPushButton("Cancel")
        cancel_button.clicked.connect(self.reject)
        buttons.addWidget(cancel_button)

        layout.addLayout(buttons)

        if self._sheets:
            self.sheet_list.setCurrentRow(initial_row)
            self.open_button.setDefault(True)
        else:
            self.create_button.setDefault(True)
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.open_button.setEnabled(self.sheet_list.currentItem() is not None)

    def _on_open_sheet(self) -> None:
        current = self.sheet_list.currentItem()
        if current is None:
            return
        self.selected_page = current.data(QtCore.Qt.UserRole)
        self.action = "open_sheet"
        self.accept()

    def _on_create_new(self) -> None:
        self.selected_page = None
        self.action = "create_new"
        self.accept()


class NewTemplateDialog(QtWidgets.QDialog):
    """Prompt the user for a new template's name, save folder, unit system, and page size."""

    def __init__(
        self,
        parent: Optional[QtWidgets.QWidget] = None,
        default_dir: str = "",
        preferences: Optional[UnitPreferences] = None,
    ):
        super().__init__(parent)
        from .freecad_commands import get_unit_preferences

        self.preferences = preferences or get_unit_preferences()
        self.template_name: str = ""
        self.save_dir: str = default_dir or os.path.expanduser("~")
        self.template_path: str = ""
        self.page_width: float = 297.0
        self.page_height: float = 210.0
        self.orientation: str = "landscape"

        self.setWindowTitle("Create New Template")
        self.resize(540, 270)

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Custom_ANSI_B")
        self.name_edit.textChanged.connect(self._update_preview)
        form.addRow("Template Name:", self.name_edit)

        folder_row = QtWidgets.QHBoxLayout()
        self.dir_edit = QtWidgets.QLineEdit(self.save_dir)
        self.dir_edit.textChanged.connect(self._update_preview)
        browse_btn = QtWidgets.QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(self.dir_edit)
        folder_row.addWidget(browse_btn)
        form.addRow("Save Location:", folder_row)

        self.unit_combo = QtWidgets.QComboBox()
        for label, _, _, _ in _UNIT_PRESETS:
            self.unit_combo.addItem(label)
        self.unit_combo.setCurrentIndex(_unit_preset_index(self.preferences))
        self.unit_combo.currentIndexChanged.connect(self._on_unit_changed)
        form.addRow("Units:", self.unit_combo)

        self.preset_combo = QtWidgets.QComboBox()
        self._populate_presets()
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        form.addRow("Page Size:", self.preset_combo)

        size_row = QtWidgets.QHBoxLayout()
        self.width_edit = QtWidgets.QLineEdit()
        self.height_edit = QtWidgets.QLineEdit()
        size_row.addWidget(QtWidgets.QLabel("Width:"))
        size_row.addWidget(self.width_edit)
        size_row.addWidget(QtWidgets.QLabel("Height:"))
        size_row.addWidget(self.height_edit)
        form.addRow("Dimensions:", size_row)

        self.preview_label = QtWidgets.QLabel("")
        self.preview_label.setWordWrap(True)
        form.addRow("File Path:", self.preview_label)

        layout.addLayout(form)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        self.create_btn = QtWidgets.QPushButton("Create")
        self.create_btn.setDefault(True)
        self.create_btn.clicked.connect(self._on_create)
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.create_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

        # Default to ANSI B when imperial is selected, else A4 Landscape
        default_preset = 4 if self.preferences.system == "Imperial" else 0
        self.preset_combo.setCurrentIndex(default_preset)
        self._on_preset_changed(default_preset)
        self._update_preview()
        self.name_edit.setFocus()

    def _populate_presets(self) -> None:
        current = self.preset_combo.currentIndex()
        self.preset_combo.blockSignals(True)
        try:
            self.preset_combo.clear()
            for label, w, h in PAGE_PRESETS:
                self.preset_combo.addItem(_preset_display_label(label, w, h, self.preferences))
            if 0 <= current < len(PAGE_PRESETS):
                self.preset_combo.setCurrentIndex(current)
        finally:
            self.preset_combo.blockSignals(False)

    def _refresh_dimension_fields(self) -> None:
        self.width_edit.setText(format_length(self.page_width, self.preferences))
        self.height_edit.setText(format_length(self.page_height, self.preferences))

    def _on_unit_changed(self, index: int) -> None:
        try:
            self.page_width = parse_length(self.width_edit.text(), self.preferences)
        except ValueError:
            pass
        try:
            self.page_height = parse_length(self.height_edit.text(), self.preferences)
        except ValueError:
            pass
        _apply_unit_preset(self.preferences, index)
        self._populate_presets()
        self._refresh_dimension_fields()

    def _on_preset_changed(self, index: int) -> None:
        if 0 <= index < len(PAGE_PRESETS):
            label, w, h = PAGE_PRESETS[index]
            if label != "Custom":
                self.page_width = w
                self.page_height = h
                self._refresh_dimension_fields()

    def _browse_folder(self) -> None:
        start_dir = self.dir_edit.text().strip() or self.save_dir
        if not os.path.isdir(start_dir):
            start_dir = os.path.expanduser("~")
        chosen = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Select Template Folder", start_dir
        )
        if chosen:
            self.dir_edit.setText(os.path.normpath(chosen))

    def _computed_path(self) -> str:
        raw_name = self.name_edit.text().strip()
        folder = self.dir_edit.text().strip()
        if not raw_name or not folder:
            return ""
        filename = raw_name if raw_name.lower().endswith(".svg") else f"{raw_name}.svg"
        return os.path.normpath(os.path.join(folder, filename))

    def _update_preview(self) -> None:
        path = self._computed_path()
        self.preview_label.setText(path or "(enter a template name and save location)")

    def _on_create(self) -> None:
        from .freecad_commands import is_path_writable, set_unit_preferences

        raw_name = self.name_edit.text().strip()
        folder = self.dir_edit.text().strip()
        if not raw_name:
            QtWidgets.QMessageBox.warning(self, "Missing Name", "Please enter a name for the new template.")
            self.name_edit.setFocus()
            return

        stem = raw_name[:-4] if raw_name.lower().endswith(".svg") else raw_name
        if not stem or _INVALID_FILENAME_RE.search(stem):
            QtWidgets.QMessageBox.warning(
                self,
                "Invalid Name",
                'Template name cannot be empty or contain any of: <>:"/\\|?*',
            )
            self.name_edit.setFocus()
            return

        if not folder:
            QtWidgets.QMessageBox.warning(self, "Missing Location", "Please choose a folder to save the template.")
            self.dir_edit.setFocus()
            return

        try:
            width_mm = round(parse_length(self.width_edit.text(), self.preferences), 4)
            height_mm = round(parse_length(self.height_edit.text(), self.preferences), 4)
            if width_mm < 10.0 or height_mm < 10.0:
                raise ValueError("Page dimensions must be at least 10 mm.")
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "Invalid Dimensions", str(exc))
            return

        target_path = self._computed_path()
        if not is_path_writable(target_path):
            QtWidgets.QMessageBox.warning(
                self,
                "Read-Only Location",
                f"Cannot save templates into:\n{folder}\n\nPlease choose a writable folder.",
            )
            return

        if os.path.exists(target_path):
            reply = QtWidgets.QMessageBox.question(
                self,
                "Overwrite Existing Template?",
                f"The file already exists:\n{target_path}\n\nOverwrite it?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            )
            if reply != QtWidgets.QMessageBox.Yes:
                return

        set_unit_preferences(self.preferences)
        self.template_name = stem
        self.save_dir = os.path.normpath(folder)
        self.template_path = target_path
        self.page_width = width_mm
        self.page_height = height_mm
        self.orientation = "landscape" if self.page_width >= self.page_height else "portrait"
        self.accept()


class PageSetupDialog(QtWidgets.QDialog):
    """Edit template name and sheet dimensions in the active unit system."""

    def __init__(
        self,
        model: TemplateModel,
        parent: Optional[QtWidgets.QWidget] = None,
        preferences: Optional[UnitPreferences] = None,
    ):
        super().__init__(parent)
        self.preferences = preferences or UnitPreferences()
        self.width_mm = float(model.width)
        self.height_mm = float(model.height)

        self.setWindowTitle("Page Setup")
        self.resize(440, 200)

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        self.name_edit = QtWidgets.QLineEdit(model.name)
        form.addRow("Template Name:", self.name_edit)

        self.preset_combo = QtWidgets.QComboBox()
        for label, w, h in PAGE_PRESETS:
            self.preset_combo.addItem(_preset_display_label(label, w, h, self.preferences))
        self.preset_combo.setCurrentIndex(len(PAGE_PRESETS) - 1)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        form.addRow("Size Preset:", self.preset_combo)

        size_row = QtWidgets.QHBoxLayout()
        self.width_edit = QtWidgets.QLineEdit(format_length(self.width_mm, self.preferences))
        self.height_edit = QtWidgets.QLineEdit(format_length(self.height_mm, self.preferences))
        size_row.addWidget(QtWidgets.QLabel("Width:"))
        size_row.addWidget(self.width_edit)
        size_row.addWidget(QtWidgets.QLabel("Height:"))
        size_row.addWidget(self.height_edit)
        form.addRow("Dimensions:", size_row)

        layout.addLayout(form)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        ok_btn = QtWidgets.QPushButton("Apply")
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self._on_apply)
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(ok_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

    def _on_preset_changed(self, index: int) -> None:
        if 0 <= index < len(PAGE_PRESETS):
            label, w, h = PAGE_PRESETS[index]
            if label != "Custom":
                self.width_mm = w
                self.height_mm = h
                self.width_edit.setText(format_length(w, self.preferences))
                self.height_edit.setText(format_length(h, self.preferences))

    def _on_apply(self) -> None:
        try:
            w = round(parse_length(self.width_edit.text(), self.preferences), 4)
            h = round(parse_length(self.height_edit.text(), self.preferences), 4)
            if w < 10.0 or h < 10.0:
                raise ValueError("Page dimensions must be at least 10 mm.")
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "Invalid Dimensions", str(exc))
            return
        self.width_mm = w
        self.height_mm = h
        self.accept()


class ElementInspector(QtWidgets.QGroupBox):
    """Dedicated property inspector for selected text/field and graphic elements."""

    propertiesChanged = QtCore.Signal(dict)  # {prop_name: value} applied to selected items

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__("Selected Element Properties", parent)
        self._preferences = UnitPreferences()
        self._updating = False
        self._current_items: List[TemplateItem] = []
        self._current_color = "#000000"
        self._current_fill_color = "#ffffff"

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(6, 8, 6, 6)
        outer.setSpacing(4)

        self._stack = QtWidgets.QStackedWidget()
        outer.addWidget(self._stack)

        # Page 0: Empty selection
        empty_page = QtWidgets.QWidget()
        empty_layout = QtWidgets.QVBoxLayout(empty_page)
        empty_lbl = QtWidgets.QLabel(
            "Select an element on the canvas or in the table to edit its font, size, placement, "
            "line thickness, line style, or color."
        )
        empty_lbl.setWordWrap(True)
        empty_lbl.setAlignment(QtCore.Qt.AlignCenter)
        empty_layout.addWidget(empty_lbl)
        self._stack.addWidget(empty_page)

        # Page 1: Text / Editable Field
        self._stack.addWidget(self._build_text_page())

        # Page 2: Graphic element (line / rectangle / circle / polyline)
        self._stack.addWidget(self._build_shape_page())

        # Page 3: Multi-selection batch editor
        self._stack.addWidget(self._build_multi_page())

        self._stack.setCurrentIndex(0)

    def _build_text_page(self) -> QtWidgets.QWidget:
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        form.setContentsMargins(2, 2, 2, 2)
        form.setSpacing(5)

        self.txt_content = QtWidgets.QLineEdit()
        self.txt_content.editingFinished.connect(
            lambda: self._emit({"text": self.txt_content.text()})
        )
        form.addRow("Text:", self.txt_content)

        field_row = QtWidgets.QHBoxLayout()
        self.txt_editable = QtWidgets.QCheckBox("Editable")
        self.txt_editable.toggled.connect(self._on_text_editable_toggled)
        self.txt_field_name = QtWidgets.QLineEdit()
        self.txt_field_name.setPlaceholderText("Field name (e.g. DrawingTitle)")
        self.txt_field_name.editingFinished.connect(self._on_text_field_name_edited)
        self.txt_autofill = QtWidgets.QComboBox()
        self.txt_autofill.setToolTip(
            "Optional FreeCAD TechDraw autofill (author, date, organization, scale, sheet, title). "
            "Choose '(no autofill)' to use the literal Text value."
        )
        for key in AUTOFILL_KEYS:
            self.txt_autofill.addItem(key or "(no autofill)", key)
        self.txt_autofill.currentIndexChanged.connect(
            lambda: self._emit({"field_autofill": self.txt_autofill.currentData() or ""})
        )
        field_row.addWidget(self.txt_editable)
        field_row.addWidget(self.txt_field_name, 1)
        field_row.addWidget(self.txt_autofill)
        form.addRow("Field:", field_row)

        font_row = QtWidgets.QHBoxLayout()
        self.txt_font = QtWidgets.QComboBox()
        _populate_font_combo(self.txt_font)
        self.txt_font.activated.connect(lambda: self._emit({"font_family": self.txt_font.currentText().strip()}))
        self.txt_font.lineEdit().editingFinished.connect(
            lambda: self._emit({"font_family": self.txt_font.currentText().strip()})
        )
        self.txt_size = QtWidgets.QLineEdit()
        self.txt_size.setMaximumWidth(95)
        self.txt_size.setToolTip("Font height in active units")
        self.txt_size.editingFinished.connect(lambda: self._emit_length("font_size", self.txt_size, positive=True))
        font_row.addWidget(self.txt_font, 1)
        font_row.addWidget(QtWidgets.QLabel("Size:"))
        font_row.addWidget(self.txt_size)
        form.addRow("Font:", font_row)

        style_row = QtWidgets.QHBoxLayout()
        self.txt_bold = QtWidgets.QCheckBox("Bold")
        self.txt_bold.toggled.connect(
            lambda checked: self._emit({"font_weight": "bold" if checked else "normal"})
        )
        self.txt_italic = QtWidgets.QCheckBox("Italic")
        self.txt_italic.toggled.connect(
            lambda checked: self._emit({"font_style": "italic" if checked else "normal"})
        )
        self.txt_color_btn = QtWidgets.QPushButton("#000000")
        self.txt_color_btn.clicked.connect(lambda: self._pick_color("stroke_color", self.txt_color_btn))
        style_row.addWidget(self.txt_bold)
        style_row.addWidget(self.txt_italic)
        style_row.addStretch()
        style_row.addWidget(QtWidgets.QLabel("Color:"))
        style_row.addWidget(self.txt_color_btn)
        form.addRow("Style:", style_row)

        pos_row = QtWidgets.QHBoxLayout()
        self.txt_x = QtWidgets.QLineEdit()
        self.txt_x.editingFinished.connect(lambda: self._emit_length("x", self.txt_x))
        self.txt_y = QtWidgets.QLineEdit()
        self.txt_y.editingFinished.connect(lambda: self._emit_length("y", self.txt_y))
        pos_row.addWidget(QtWidgets.QLabel("X:"))
        pos_row.addWidget(self.txt_x)
        pos_row.addWidget(QtWidgets.QLabel("Y:"))
        pos_row.addWidget(self.txt_y)
        form.addRow("Placement:", pos_row)

        align_row = QtWidgets.QHBoxLayout()
        self.txt_align = QtWidgets.QComboBox()
        self.txt_align.addItems(["left", "center", "right"])
        self.txt_align.currentTextChanged.connect(lambda val: self._emit({"alignment": val}))
        self.txt_rot = QtWidgets.QDoubleSpinBox()
        self.txt_rot.setRange(-360.0, 360.0)
        self.txt_rot.setDecimals(1)
        self.txt_rot.setSuffix("°")
        self.txt_rot.editingFinished.connect(lambda: self._emit({"rotation": round(self.txt_rot.value(), 3)}))
        align_row.addWidget(self.txt_align)
        align_row.addWidget(QtWidgets.QLabel("Rotation:"))
        align_row.addWidget(self.txt_rot)
        align_row.addStretch()
        form.addRow("Align:", align_row)

        scroll.setWidget(page)
        return scroll

    def _build_shape_page(self) -> QtWidgets.QWidget:
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        form.setContentsMargins(2, 2, 2, 2)
        form.setSpacing(5)

        self.shp_kind_label = QtWidgets.QLabel("")
        form.addRow("Element:", self.shp_kind_label)

        pos_row = QtWidgets.QHBoxLayout()
        self.shp_x_lbl = QtWidgets.QLabel("X:")
        self.shp_x = QtWidgets.QLineEdit()
        self.shp_x.editingFinished.connect(lambda: self._emit_length("x", self.shp_x))
        self.shp_y_lbl = QtWidgets.QLabel("Y:")
        self.shp_y = QtWidgets.QLineEdit()
        self.shp_y.editingFinished.connect(lambda: self._emit_length("y", self.shp_y))
        pos_row.addWidget(self.shp_x_lbl)
        pos_row.addWidget(self.shp_x)
        pos_row.addWidget(self.shp_y_lbl)
        pos_row.addWidget(self.shp_y)
        form.addRow("Placement:", pos_row)

        self.shp_dim_container = QtWidgets.QWidget()
        dim_row = QtWidgets.QHBoxLayout(self.shp_dim_container)
        dim_row.setContentsMargins(0, 0, 0, 0)
        self.shp_w_lbl = QtWidgets.QLabel("W:")
        self.shp_w = QtWidgets.QLineEdit()
        self.shp_w.editingFinished.connect(self._on_shape_w_edited)
        self.shp_h_lbl = QtWidgets.QLabel("H:")
        self.shp_h = QtWidgets.QLineEdit()
        self.shp_h.editingFinished.connect(self._on_shape_h_edited)
        dim_row.addWidget(self.shp_w_lbl)
        dim_row.addWidget(self.shp_w)
        dim_row.addWidget(self.shp_h_lbl)
        dim_row.addWidget(self.shp_h)
        form.addRow("Geometry:", self.shp_dim_container)

        stroke_row = QtWidgets.QHBoxLayout()
        self.shp_thickness = QtWidgets.QLineEdit()
        self.shp_thickness.setMaximumWidth(95)
        self.shp_thickness.setToolTip("Line thickness in active units")
        self.shp_thickness.editingFinished.connect(
            lambda: self._emit_length("stroke_width", self.shp_thickness, positive=True)
        )
        self.shp_line_style = QtWidgets.QComboBox()
        self.shp_line_style.addItems(list(LINE_STYLES))
        self.shp_line_style.currentTextChanged.connect(self._on_shape_line_style_changed)
        stroke_row.addWidget(self.shp_thickness)
        stroke_row.addWidget(QtWidgets.QLabel("Style:"))
        stroke_row.addWidget(self.shp_line_style, 1)
        form.addRow("Line Thickness:", stroke_row)

        self.shp_dash_container = QtWidgets.QWidget()
        dash_row = QtWidgets.QHBoxLayout(self.shp_dash_container)
        dash_row.setContentsMargins(0, 0, 0, 0)
        self.shp_custom_dash = QtWidgets.QLineEdit()
        self.shp_custom_dash.setPlaceholderText("e.g. 4, 2, 1, 2 (dash, gap in active units)")
        self.shp_custom_dash.editingFinished.connect(self._on_custom_dash_edited)
        dash_row.addWidget(self.shp_custom_dash)
        self.shp_dash_label = QtWidgets.QLabel("Dash Pattern:")
        form.addRow(self.shp_dash_label, self.shp_dash_container)

        color_row = QtWidgets.QHBoxLayout()
        self.shp_color_btn = QtWidgets.QPushButton("#000000")
        self.shp_color_btn.clicked.connect(lambda: self._pick_color("stroke_color", self.shp_color_btn))
        self.shp_fill_check = QtWidgets.QCheckBox("Fill")
        self.shp_fill_check.toggled.connect(self._on_fill_toggled)
        self.shp_fill_btn = QtWidgets.QPushButton("#ffffff")
        self.shp_fill_btn.clicked.connect(lambda: self._pick_color("fill_color", self.shp_fill_btn))
        color_row.addWidget(self.shp_color_btn)
        color_row.addSpacing(12)
        color_row.addWidget(self.shp_fill_check)
        color_row.addWidget(self.shp_fill_btn)
        color_row.addStretch()
        form.addRow("Line Color:", color_row)

        scroll.setWidget(page)
        return scroll

    def _build_multi_page(self) -> QtWidgets.QWidget:
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        form.setContentsMargins(2, 2, 2, 2)
        form.setSpacing(5)

        self.multi_summary = QtWidgets.QLabel("")
        form.addRow("Selection:", self.multi_summary)

        # Shared text controls
        self.multi_text_box = QtWidgets.QWidget()
        mt_form = QtWidgets.QFormLayout(self.multi_text_box)
        mt_form.setContentsMargins(0, 0, 0, 0)
        mt_form.setSpacing(4)

        mfont_row = QtWidgets.QHBoxLayout()
        self.multi_font = QtWidgets.QComboBox()
        _populate_font_combo(self.multi_font)
        self.multi_font.activated.connect(lambda: self._emit({"font_family": self.multi_font.currentText().strip()}))
        self.multi_font_size = QtWidgets.QLineEdit()
        self.multi_font_size.setMaximumWidth(95)
        self.multi_font_size.setPlaceholderText("Size")
        self.multi_font_size.editingFinished.connect(
            lambda: self._emit_length("font_size", self.multi_font_size, positive=True)
        )
        mfont_row.addWidget(self.multi_font, 1)
        mfont_row.addWidget(self.multi_font_size)
        mt_form.addRow("Text Font:", mfont_row)

        malign_row = QtWidgets.QHBoxLayout()
        self.multi_weight = QtWidgets.QComboBox()
        self.multi_weight.addItems(["(keep)", "normal", "bold"])
        self.multi_weight.currentTextChanged.connect(
            lambda val: self._emit({"font_weight": val}) if val != "(keep)" else None
        )
        self.multi_style = QtWidgets.QComboBox()
        self.multi_style.addItems(["(keep)", "normal", "italic"])
        self.multi_style.currentTextChanged.connect(
            lambda val: self._emit({"font_style": val}) if val != "(keep)" else None
        )
        self.multi_align = QtWidgets.QComboBox()
        self.multi_align.addItems(["(keep)", "left", "center", "right"])
        self.multi_align.currentTextChanged.connect(
            lambda val: self._emit({"alignment": val}) if val != "(keep)" else None
        )
        malign_row.addWidget(self.multi_weight)
        malign_row.addWidget(self.multi_style)
        malign_row.addWidget(self.multi_align)
        mt_form.addRow("Text Style:", malign_row)
        form.addRow(self.multi_text_box)

        # Shared line controls
        self.multi_shape_box = QtWidgets.QWidget()
        ms_form = QtWidgets.QFormLayout(self.multi_shape_box)
        ms_form.setContentsMargins(0, 0, 0, 0)
        ms_form.setSpacing(4)

        mstroke_row = QtWidgets.QHBoxLayout()
        self.multi_thickness = QtWidgets.QLineEdit()
        self.multi_thickness.setMaximumWidth(95)
        self.multi_thickness.setPlaceholderText("Thickness")
        self.multi_thickness.editingFinished.connect(
            lambda: self._emit_length("stroke_width", self.multi_thickness, positive=True)
        )
        self.multi_line_style = QtWidgets.QComboBox()
        self.multi_line_style.addItems(["(keep)", "solid", "dashed", "dotted", "dash-dot", "dash-dot-dot"])
        self.multi_line_style.currentTextChanged.connect(
            lambda val: self._emit({"line_style": val}) if val != "(keep)" else None
        )
        mstroke_row.addWidget(self.multi_thickness)
        mstroke_row.addWidget(self.multi_line_style, 1)
        ms_form.addRow("Line:", mstroke_row)
        form.addRow(self.multi_shape_box)

        self.multi_color_btn = QtWidgets.QPushButton("Set Color...")
        self.multi_color_btn.clicked.connect(lambda: self._pick_color("stroke_color", self.multi_color_btn))
        form.addRow("Color:", self.multi_color_btn)

        scroll.setWidget(page)
        return scroll

    def _emit(self, payload: Dict[str, Any]) -> None:
        if self._updating or not self._current_items:
            return
        self.propertiesChanged.emit(payload)

    def _emit_length(self, prop: str, line_edit: QtWidgets.QLineEdit, positive: bool = False) -> None:
        if self._updating or not self._current_items:
            return
        raw = line_edit.text().strip()
        if not raw:
            return
        try:
            val_mm = round(parse_length(raw, self._preferences), 4)
            if positive and val_mm <= 0:
                return
        except ValueError:
            return
        self._emit({prop: val_mm})

    def _on_text_editable_toggled(self, checked: bool) -> None:
        if self._updating or not self._current_items:
            return
        self.txt_field_name.setEnabled(checked)
        self.txt_autofill.setEnabled(checked)
        if checked:
            name = self.txt_field_name.text().strip() or "Field"
            self.txt_field_name.setText(name)
            self._emit({"field_label": name})
        else:
            self._emit({"field_label": ""})

    def _on_text_field_name_edited(self) -> None:
        if self._updating or not self._current_items:
            return
        if self.txt_editable.isChecked():
            self._emit({"field_label": self.txt_field_name.text().strip()})

    def _on_shape_w_edited(self) -> None:
        if self._updating or len(self._current_items) != 1:
            return
        kind = self._current_items[0].kind
        if kind == "rectangle":
            self._emit_length("width", self.shp_w, positive=True)
        elif kind == "line":
            self._emit_length("x2", self.shp_w)
        elif kind == "circle":
            self._emit_length("radius", self.shp_w, positive=True)

    def _on_shape_h_edited(self) -> None:
        if self._updating or len(self._current_items) != 1:
            return
        kind = self._current_items[0].kind
        if kind == "rectangle":
            self._emit_length("height", self.shp_h, positive=True)
        elif kind == "line":
            self._emit_length("y2", self.shp_h)

    def _on_shape_line_style_changed(self, style_name: str) -> None:
        is_custom = style_name == "custom"
        self.shp_dash_label.setVisible(is_custom)
        self.shp_dash_container.setVisible(is_custom)
        if self._updating or not self._current_items:
            return
        payload: Dict[str, Any] = {"line_style": style_name}
        if is_custom and not self.shp_custom_dash.text().strip():
            # Seed custom dash with current pattern in active display units.
            item = self._current_items[0]
            pat = dash_pattern_mm("dashed", item.stroke_width)
            disp = ", ".join(f"{mm_to_display(v, self._preferences):.3g}" for v in pat)
            self.shp_custom_dash.setText(disp)
            payload["stroke_dasharray"] = ",".join(f"{v:.3f}".rstrip("0").rstrip(".") for v in pat)
        self._emit(payload)

    def _on_custom_dash_edited(self) -> None:
        if self._updating or not self._current_items:
            return
        raw = self.shp_custom_dash.text().strip()
        parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
        mm_vals: List[float] = []
        for part in parts:
            try:
                v = parse_length(part, self._preferences)
                if v > 0:
                    mm_vals.append(round(v, 3))
            except ValueError:
                return
        if mm_vals:
            formatted = ",".join(f"{v:.3f}".rstrip("0").rstrip(".") or "0" for v in mm_vals)
            self._emit({"line_style": "custom", "stroke_dasharray": formatted})

    def _on_fill_toggled(self, checked: bool) -> None:
        self.shp_fill_btn.setEnabled(checked)
        if self._updating or not self._current_items:
            return
        if checked:
            self._emit({"fill_color": self._current_fill_color or "#ffffff"})
        else:
            self._emit({"fill_color": "none"})

    def _pick_color(self, prop: str, button: QtWidgets.QPushButton) -> None:
        if not self._current_items:
            return
        initial_str = self._current_fill_color if prop == "fill_color" else self._current_color
        initial = QtGui.QColor(initial_str or "#000000")
        chosen = QtWidgets.QColorDialog.getColor(initial, self, "Select Color")
        if not chosen.isValid():
            return
        hex_color = chosen.name()
        if prop == "fill_color":
            self._current_fill_color = hex_color
        else:
            self._current_color = hex_color
        _style_color_button(button, hex_color)
        self._emit({prop: hex_color})

    def update_selection(
        self,
        model: TemplateModel,
        items: List[TemplateItem],
        preferences: UnitPreferences,
    ) -> None:
        self._preferences = preferences
        self._current_items = list(items)
        self._updating = True
        try:
            if not items:
                self._stack.setCurrentIndex(0)
                return

            if len(items) == 1:
                item = items[0]
                self._current_color = item.stroke_color or "#000000"
                if item.kind == "text":
                    self._stack.setCurrentIndex(1)
                    self.txt_content.setText(item.text or "")
                    field_label = model.field_label_for_item(item)
                    autofill = model.field_autofill_for_item(item)
                    is_editable = bool(field_label)
                    self.txt_editable.setChecked(is_editable)
                    self.txt_field_name.setText(field_label)
                    self.txt_field_name.setEnabled(is_editable)
                    self.txt_autofill.setEnabled(is_editable)
                    af_idx = self.txt_autofill.findData(autofill)
                    self.txt_autofill.setCurrentIndex(af_idx if af_idx >= 0 else 0)

                    self.txt_font.setCurrentText(item.font_family or "DejaVu Sans")
                    self.txt_size.setText(format_length(item.font_size, preferences, fine=True))
                    self.txt_bold.setChecked(str(item.font_weight).lower() == "bold")
                    self.txt_italic.setChecked(str(getattr(item, "font_style", "normal")).lower() == "italic")
                    _style_color_button(self.txt_color_btn, self._current_color)
                    self.txt_x.setText(format_length(item.x, preferences))
                    self.txt_y.setText(format_length(item.y, preferences))
                    a_idx = self.txt_align.findText(item.alignment or "left")
                    self.txt_align.setCurrentIndex(a_idx if a_idx >= 0 else 0)
                    self.txt_rot.setValue(float(item.rotation or 0.0))
                else:
                    self._stack.setCurrentIndex(2)
                    kind = item.kind
                    if kind == "polyline":
                        self.shp_kind_label.setText(f"Polyline ({len(item.points)} points)")
                    else:
                        self.shp_kind_label.setText(kind.capitalize())

                    is_line = kind == "line" and len(item.points) >= 2
                    is_poly = kind == "polyline" and bool(item.points)
                    is_rect = kind == "rectangle"
                    is_circle = kind == "circle"

                    x_val = item.points[0][0] if (is_line or is_poly) else item.x
                    y_val = item.points[0][1] if (is_line or is_poly) else item.y
                    self.shp_x_lbl.setText("X1:" if is_line else ("Center X:" if is_circle else "X:"))
                    self.shp_y_lbl.setText("Y1:" if is_line else ("Center Y:" if is_circle else "Y:"))
                    self.shp_x.setText(format_length(x_val, preferences))
                    self.shp_y.setText(format_length(y_val, preferences))

                    self.shp_dim_container.setVisible(not is_poly)
                    if is_rect:
                        self.shp_w_lbl.setText("W:")
                        self.shp_h_lbl.setText("H:")
                        self.shp_w.setText(format_length(item.width, preferences))
                        self.shp_h.setText(format_length(item.height, preferences))
                        self.shp_h_lbl.setVisible(True)
                        self.shp_h.setVisible(True)
                    elif is_line:
                        self.shp_w_lbl.setText("X2:")
                        self.shp_h_lbl.setText("Y2:")
                        self.shp_w.setText(format_length(item.points[1][0], preferences))
                        self.shp_h.setText(format_length(item.points[1][1], preferences))
                        self.shp_h_lbl.setVisible(True)
                        self.shp_h.setVisible(True)
                    elif is_circle:
                        self.shp_w_lbl.setText("Radius:")
                        self.shp_w.setText(format_length(item.radius, preferences))
                        self.shp_h_lbl.setVisible(False)
                        self.shp_h.setVisible(False)

                    self.shp_thickness.setText(format_length(item.stroke_width, preferences, fine=True))
                    lstyle = getattr(item, "line_style", "solid") or "solid"
                    ls_idx = self.shp_line_style.findText(lstyle)
                    self.shp_line_style.setCurrentIndex(ls_idx if ls_idx >= 0 else 0)
                    is_custom = lstyle == "custom"
                    self.shp_dash_label.setVisible(is_custom)
                    self.shp_dash_container.setVisible(is_custom)
                    if is_custom:
                        pat = parse_dasharray_mm(getattr(item, "stroke_dasharray", ""))
                        self.shp_custom_dash.setText(
                            ", ".join(f"{mm_to_display(v, preferences):.3g}" for v in pat)
                        )
                    else:
                        self.shp_custom_dash.clear()

                    _style_color_button(self.shp_color_btn, self._current_color)

                    can_fill = is_rect or is_circle
                    self.shp_fill_check.setVisible(can_fill)
                    self.shp_fill_btn.setVisible(can_fill)
                    raw_fill = (getattr(item, "fill_color", "none") or "none").strip()
                    has_fill = can_fill and raw_fill.lower() not in ("", "none", "transparent")
                    self.shp_fill_check.setChecked(has_fill)
                    self.shp_fill_btn.setEnabled(has_fill)
                    self._current_fill_color = raw_fill if has_fill else "#ffffff"
                    _style_color_button(self.shp_fill_btn, self._current_fill_color)
                return

            # Multi-selection
            self._stack.setCurrentIndex(3)
            text_items = [i for i in items if i.kind == "text"]
            shape_items = [i for i in items if i.kind != "text"]
            parts = []
            if text_items:
                parts.append(f"{len(text_items)} text")
            if shape_items:
                parts.append(f"{len(shape_items)} graphic")
            self.multi_summary.setText(f"{len(items)} elements selected ({', '.join(parts)})")
            self.multi_text_box.setVisible(bool(text_items))
            self.multi_shape_box.setVisible(bool(shape_items))
            if text_items:
                self.multi_font.setCurrentText(text_items[0].font_family or "DejaVu Sans")
                self.multi_font_size.setText(format_length(text_items[0].font_size, preferences, fine=True))
                self.multi_weight.setCurrentIndex(0)
                self.multi_style.setCurrentIndex(0)
                self.multi_align.setCurrentIndex(0)
            if shape_items:
                self.multi_thickness.setText(format_length(shape_items[0].stroke_width, preferences, fine=True))
                self.multi_line_style.setCurrentIndex(0)
            self._current_color = items[0].stroke_color or "#000000"
            _style_color_button(self.multi_color_btn, self._current_color)
        finally:
            self._updating = False


class TemplateEditor(QtWidgets.QDialog):
    def __init__(
        self,
        parent=None,
        document=None,
        model=None,
        target_page=None,
        template_path: Optional[str] = None,
        import_warnings: Optional[List[str]] = None,
    ):
        super().__init__(parent)
        from .freecad_commands import get_unit_preferences, model_field_states

        self.document = document
        self.target_page = target_page
        self.template_path = template_path
        self.import_warnings = list(import_warnings or [])
        self.model = model or TemplateModel()
        self.preferences = get_unit_preferences()
        self.dirty = False
        self._original_field_states: Dict[str, Tuple[str, str]] = model_field_states(self.model)

        self._undo_stack: List[Dict[str, Any]] = []
        self._redo_stack: List[Dict[str, Any]] = []
        self._row_item_ids: List[str] = []
        self._grid_presets: List[Tuple[str, float]] = []
        self._last_cursor_mm: Optional[Tuple[float, float]] = None
        self._populating_table = False
        self._syncing_selection = False
        self._did_initial_fit = False

        self._update_window_title()
        self.resize(1360, 840)
        self._build_ui()
        self._setup_shortcuts()
        self._rebuild_grid_step_combo(preserve_closest=False)
        self._refresh_all()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._did_initial_fit:
            self._did_initial_fit = True
            QtCore.QTimer.singleShot(0, self.canvas.fit_page)

    def _update_window_title(self) -> None:
        parts = ["SheetTemplatizor"]
        if self.target_page is not None:
            parts.append(getattr(self.target_page, "Label", None) or getattr(self.target_page, "Name", "Sheet"))
        if self.template_path:
            parts.append(os.path.basename(self.template_path))
        elif self.model.name:
            parts.append(self.model.name)
        title = " - ".join(parts)
        if self.dirty:
            title += " *"
        self.setWindowTitle(title)

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Header info bar
        self.info_label = QtWidgets.QLabel()
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)

        # Row 1: Navigation, View & Grid
        view_bar = QtWidgets.QHBoxLayout()
        view_bar.setSpacing(4)

        self.select_btn = QtWidgets.QPushButton("Select")
        self.select_btn.setCheckable(True)
        self.select_btn.setChecked(True)
        self.select_btn.setToolTip("Select, drag, and resize elements (drag box for multi-select)")
        self.select_btn.clicked.connect(lambda: self._set_tool_mode("select"))

        self.pan_btn = QtWidgets.QPushButton("Pan")
        self.pan_btn.setCheckable(True)
        self.pan_btn.setToolTip("Pan preview canvas (or use Middle-Mouse / Space+Drag anytime)")
        self.pan_btn.clicked.connect(lambda: self._set_tool_mode("pan"))

        view_bar.addWidget(self.select_btn)
        view_bar.addWidget(self.pan_btn)
        view_bar.addWidget(self._vsep())

        zoom_in_btn = QtWidgets.QPushButton("Zoom +")
        zoom_in_btn.setToolTip("Zoom in (Mouse Wheel Up / +)")
        zoom_in_btn.clicked.connect(lambda: self.canvas.zoom_in())
        zoom_out_btn = QtWidgets.QPushButton("Zoom -")
        zoom_out_btn.setToolTip("Zoom out (Mouse Wheel Down / -)")
        zoom_out_btn.clicked.connect(lambda: self.canvas.zoom_out())
        fit_btn = QtWidgets.QPushButton("Fit Page")
        fit_btn.setToolTip("Fit entire sheet in view (F / Ctrl+0)")
        fit_btn.clicked.connect(lambda: self.canvas.fit_page())
        zoom_sel_btn = QtWidgets.QPushButton("Zoom Selection")
        zoom_sel_btn.setToolTip("Zoom to selected element(s)")
        zoom_sel_btn.clicked.connect(lambda: self.canvas.zoom_to_selection())
        self.zoom_label = QtWidgets.QLabel("100%")
        self.zoom_label.setMinimumWidth(48)
        self.zoom_label.setAlignment(QtCore.Qt.AlignCenter)

        view_bar.addWidget(zoom_in_btn)
        view_bar.addWidget(zoom_out_btn)
        view_bar.addWidget(fit_btn)
        view_bar.addWidget(zoom_sel_btn)
        view_bar.addWidget(self.zoom_label)
        view_bar.addWidget(self._vsep())

        self.grid_check = QtWidgets.QCheckBox("Grid")
        self.grid_check.setChecked(True)
        self.grid_check.toggled.connect(self._on_grid_options_changed)
        self.snap_check = QtWidgets.QCheckBox("Snap")
        self.snap_check.setChecked(False)
        self.snap_check.toggled.connect(self._on_grid_options_changed)
        self.grid_step_combo = QtWidgets.QComboBox()
        self.grid_step_combo.currentIndexChanged.connect(self._on_grid_options_changed)

        view_bar.addWidget(self.grid_check)
        view_bar.addWidget(self.snap_check)
        view_bar.addWidget(self.grid_step_combo)
        view_bar.addStretch()

        view_bar.addWidget(QtWidgets.QLabel("Units:"))
        self.unit_combo = QtWidgets.QComboBox()
        for label, _, _, _ in _UNIT_PRESETS:
            self.unit_combo.addItem(label)
        self.unit_combo.setCurrentIndex(_unit_preset_index(self.preferences))
        self.unit_combo.currentIndexChanged.connect(self._on_unit_changed)
        view_bar.addWidget(self.unit_combo)

        layout.addLayout(view_bar)

        # Row 2: Element Creation & Editing Tools
        edit_bar = QtWidgets.QHBoxLayout()
        edit_bar.setSpacing(4)

        for label, kind in (
            ("+ Line", "line"),
            ("+ Rectangle", "rectangle"),
            ("+ Circle", "circle"),
            ("+ Text", "text"),
            ("+ Editable Field", "field"),
        ):
            btn = QtWidgets.QPushButton(label)
            btn.clicked.connect(lambda checked=False, value=kind: self.add_item(value))
            edit_bar.addWidget(btn)

        edit_bar.addWidget(self._vsep())

        self.undo_btn = QtWidgets.QPushButton("Undo")
        self.undo_btn.setToolTip("Undo (Ctrl+Z)")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = QtWidgets.QPushButton("Redo")
        self.redo_btn.setToolTip("Redo (Ctrl+Y)")
        self.redo_btn.clicked.connect(self.redo)
        self.dup_btn = QtWidgets.QPushButton("Duplicate")
        self.dup_btn.setToolTip("Duplicate selected elements (Ctrl+D)")
        self.dup_btn.clicked.connect(self.duplicate_selected)
        self.del_btn = QtWidgets.QPushButton("Delete")
        self.del_btn.setToolTip("Delete selected elements (Del)")
        self.del_btn.clicked.connect(self.delete_selected)
        page_btn = QtWidgets.QPushButton("Page Setup...")
        page_btn.clicked.connect(self.open_page_setup)

        edit_bar.addWidget(self.undo_btn)
        edit_bar.addWidget(self.redo_btn)
        edit_bar.addWidget(self.dup_btn)
        edit_bar.addWidget(self.del_btn)
        edit_bar.addWidget(page_btn)
        edit_bar.addStretch()

        layout.addLayout(edit_bar)

        # Main workspace splitter: interactive preview left, editable spreadsheet right
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self.canvas = TemplateCanvas(self)
        self.canvas.selectionChangedIds.connect(self._on_canvas_selection_changed)
        self.canvas.itemsMoved.connect(self._on_canvas_items_moved)
        self.canvas.itemGeometryEdited.connect(self._on_canvas_geometry_edited)
        self.canvas.itemActivated.connect(self._on_canvas_item_activated)
        self.canvas.cursorMovedMm.connect(self._on_cursor_moved)
        self.canvas.zoomChanged.connect(self._on_zoom_changed)
        self.canvas.nudgeRequested.connect(self._on_nudge_requested)
        self.canvas.deleteRequested.connect(self.delete_selected)
        splitter.addWidget(self.canvas)

        right_panel = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(4)

        filter_bar = QtWidgets.QHBoxLayout()
        self.type_filter = QtWidgets.QComboBox()
        for label, _ in _TYPE_FILTERS:
            self.type_filter.addItem(label)
        self.type_filter.currentIndexChanged.connect(lambda: self._populate_table())

        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Filter text, field name, font...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda: self._populate_table())

        self.count_label = QtWidgets.QLabel("0 items")
        filter_bar.addWidget(self.type_filter)
        filter_bar.addWidget(self.search_edit, 1)
        filter_bar.addWidget(self.count_label)
        right_layout.addLayout(filter_bar)

        self.properties = QtWidgets.QTableWidget(0, len(COLUMN_HEADERS))
        self.properties.setHorizontalHeaderLabels(COLUMN_HEADERS)
        self.properties.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.properties.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.properties.setAlternatingRowColors(True)
        self.properties.setEditTriggers(
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
            | QtWidgets.QAbstractItemView.AnyKeyPressed
        )
        self.properties.verticalHeader().setDefaultSectionSize(22)
        self.properties.setItemDelegateForColumn(COL_WEIGHT, _ChoiceDelegate(["normal", "bold"], self.properties))
        self.properties.setItemDelegateForColumn(COL_FONT_STYLE, _ChoiceDelegate(["normal", "italic"], self.properties))
        self.properties.setItemDelegateForColumn(COL_ALIGN, _ChoiceDelegate(["left", "center", "right"], self.properties))
        self.properties.setItemDelegateForColumn(
            COL_LINE_STYLE,
            _ChoiceDelegate(["solid", "dashed", "dotted", "dash-dot", "dash-dot-dot"], self.properties),
        )
        self.properties.itemChanged.connect(self._on_table_item_changed)
        self.properties.itemSelectionChanged.connect(self._on_table_selection_changed)

        header = self.properties.horizontalHeader()
        header.setStretchLastSection(True)
        header.resizeSection(COL_TYPE, 64)
        header.resizeSection(COL_TEXT, 125)
        header.resizeSection(COL_FIELD, 105)
        header.resizeSection(COL_X, 74)
        header.resizeSection(COL_Y, 74)
        header.resizeSection(COL_W_X2_R, 74)
        header.resizeSection(COL_H_Y2, 74)
        header.resizeSection(COL_FONT_SIZE, 70)
        header.resizeSection(COL_FONT, 90)
        header.resizeSection(COL_WEIGHT, 60)
        header.resizeSection(COL_FONT_STYLE, 56)
        header.resizeSection(COL_ALIGN, 58)
        header.resizeSection(COL_ROTATION, 58)
        header.resizeSection(COL_STROKE, 70)
        header.resizeSection(COL_LINE_STYLE, 78)
        header.resizeSection(COL_COLOR, 82)

        right_splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        right_splitter.addWidget(self.properties)

        self.inspector = ElementInspector(self)
        self.inspector.propertiesChanged.connect(self._on_inspector_properties_changed)
        right_splitter.addWidget(self.inspector)
        right_splitter.setStretchFactor(0, 3)
        right_splitter.setStretchFactor(1, 2)
        right_splitter.setSizes([420, 280])

        right_layout.addWidget(right_splitter, 1)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([760, 580])
        layout.addWidget(splitter, 1)

        # Bottom status & file actions bar
        bottom_bar = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel(
            "Wheel: Zoom | Middle-drag or Space+drag: Pan | Drag items/handles to adjust | Arrows: Nudge"
        )
        bottom_bar.addWidget(self.status_label, 1)

        save_button = QtWidgets.QPushButton("Save")
        save_button.setToolTip("Save template (Ctrl+S)")
        save_button.clicked.connect(self.save_current)
        save_as_button = QtWidgets.QPushButton("Save As New")
        save_as_button.clicked.connect(self.save_as_new)
        apply_button = QtWidgets.QPushButton("Apply")
        apply_button.setToolTip("Apply changes to the active FreeCAD sheet")
        apply_button.clicked.connect(self.apply_changes)
        close_button = QtWidgets.QPushButton("Close")
        close_button.clicked.connect(self.close)

        bottom_bar.addWidget(save_button)
        bottom_bar.addWidget(save_as_button)
        bottom_bar.addWidget(apply_button)
        bottom_bar.addWidget(close_button)
        layout.addLayout(bottom_bar)

        self._update_info_label()
        self._update_action_states()

    @staticmethod
    def _vsep() -> QtWidgets.QFrame:
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.VLine)
        line.setFrameShadow(QtWidgets.QFrame.Sunken)
        return line

    def _setup_shortcuts(self) -> None:
        shortcut_cls = getattr(QtGui, "QShortcut", None) or getattr(QtWidgets, "QShortcut")
        shortcut_cls(QtGui.QKeySequence.Undo, self, activated=self.undo)
        shortcut_cls(QtGui.QKeySequence.Redo, self, activated=self.redo)
        shortcut_cls(QtGui.QKeySequence("Ctrl+D"), self, activated=self.duplicate_selected)
        shortcut_cls(QtGui.QKeySequence.Save, self, activated=self.save_current)
        shortcut_cls(QtGui.QKeySequence("Ctrl+0"), self, activated=self.canvas.fit_page)

    def _set_tool_mode(self, mode: str) -> None:
        self.select_btn.setChecked(mode == "select")
        self.pan_btn.setChecked(mode == "pan")
        self.canvas.set_tool_mode(mode)

    def _rebuild_grid_step_combo(self, preserve_closest: bool = True) -> None:
        prev_step_mm = self.canvas.grid_step_mm
        self._grid_presets = grid_presets(self.preferences)
        self.grid_step_combo.blockSignals(True)
        try:
            self.grid_step_combo.clear()
            for label, _ in self._grid_presets:
                self.grid_step_combo.addItem(label)
            if preserve_closest and self._grid_presets:
                best_idx = min(
                    range(len(self._grid_presets)),
                    key=lambda i: abs(self._grid_presets[i][1] - prev_step_mm),
                )
            else:
                best_idx = min(default_grid_index(self.preferences), len(self._grid_presets) - 1)
            self.grid_step_combo.setCurrentIndex(max(best_idx, 0))
        finally:
            self.grid_step_combo.blockSignals(False)

        normal_step, fine_step = nudge_steps_mm(self.preferences)
        self.canvas.set_nudge_steps(normal_step, fine_step)
        self._on_grid_options_changed()

    def _on_grid_options_changed(self) -> None:
        idx = self.grid_step_combo.currentIndex()
        if 0 <= idx < len(self._grid_presets):
            step = self._grid_presets[idx][1]
        else:
            step = 5.0
        self.canvas.set_grid_options(self.grid_check.isChecked(), self.snap_check.isChecked(), step)
        self._update_status_bar()

    def _on_unit_changed(self, index: int) -> None:
        from .freecad_commands import set_unit_preferences

        _apply_unit_preset(self.preferences, index)
        set_unit_preferences(self.preferences)
        self._apply_unit_refresh()

    def set_unit_system(self, value: str) -> None:
        from .freecad_commands import set_unit_preferences

        self.preferences.system = value
        idx = _unit_preset_index(self.preferences)
        self.unit_combo.blockSignals(True)
        try:
            self.unit_combo.setCurrentIndex(idx)
        finally:
            self.unit_combo.blockSignals(False)
        set_unit_preferences(self.preferences)
        self._apply_unit_refresh()

    def _apply_unit_refresh(self) -> None:
        self._rebuild_grid_step_combo(preserve_closest=True)
        self._update_info_label()
        self._populate_table()
        self._refresh_inspector()
        self._update_status_bar()

    def _push_undo(self) -> None:
        self._undo_stack.append(self.model.snapshot())
        if len(self._undo_stack) > 100:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_action_states()

    def _mark_dirty(self) -> None:
        self.dirty = True
        self._update_window_title()
        self._update_action_states()

    def _update_action_states(self) -> None:
        has_sel = bool(self.canvas.selected_item_ids())
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self.redo_btn.setEnabled(bool(self._redo_stack))
        self.dup_btn.setEnabled(has_sel)
        self.del_btn.setEnabled(has_sel)

    def _update_info_label(self) -> None:
        details = []
        if self.target_page is not None:
            sheet_label = getattr(self.target_page, "Label", None) or getattr(self.target_page, "Name", "Sheet")
            details.append(f"Sheet: {sheet_label}")
        if self.template_path:
            details.append(f"Template: {self.template_path}")
        else:
            details.append(f"Template: {self.model.name} (unsaved)")
        w_str = format_length(self.model.width, self.preferences)
        h_str = format_length(self.model.height, self.preferences)
        details.append(f"Size: {w_str} x {h_str}")
        if self.import_warnings:
            details.append(f"Import notes: {len(self.import_warnings)} (hover for details)")
        self.info_label.setText("   |   ".join(details))
        if self.import_warnings:
            self.info_label.setToolTip("\n".join(self.import_warnings))

    def _on_zoom_changed(self, zoom: float) -> None:
        self.zoom_label.setText(f"{int(round(zoom * 100))}%")

    def _update_status_bar(self) -> None:
        sel_count = len(self.canvas.selected_item_ids())
        parts: List[str] = []
        if self._last_cursor_mm is not None:
            x_mm, y_mm = self._last_cursor_mm
            parts.append(
                f"X: {format_length(x_mm, self.preferences)}   Y: {format_length(y_mm, self.preferences)}"
            )
        if self.grid_step_combo.currentText():
            snap_state = "ON" if self.snap_check.isChecked() else "OFF"
            parts.append(f"Grid: {self.grid_step_combo.currentText()} (Snap {snap_state})")
        if sel_count:
            parts.append(f"{sel_count} selected")
        if parts:
            self.status_label.setText("   |   ".join(parts))

    def _on_cursor_moved(self, x_mm: float, y_mm: float) -> None:
        self._last_cursor_mm = (x_mm, y_mm)
        self._update_status_bar()

    def _viewport_center_mm(self) -> Tuple[float, float]:
        center = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        cx = max(5.0, min(self.model.width - 5.0, center.x()))
        cy = max(5.0, min(self.model.height - 5.0, center.y()))
        if self.canvas.snap_enabled and self.canvas.grid_step_mm > 0:
            s = self.canvas.grid_step_mm
            cx = round(cx / s) * s
            cy = round(cy / s) * s
        return round(cx, 4), round(cy, 4)

    def add_item(self, kind: str) -> TemplateItem:
        self._push_undo()
        cx, cy = self._viewport_center_mm()
        is_imp = self.preferences.system == "Imperial"
        half_w = 19.05 if is_imp else 20.0   # 1.5" vs 40 mm
        half_h = 9.525 if is_imp else 10.0   # 0.75" vs 20 mm
        radius = 12.7 if is_imp else 10.0    # 0.5" vs 10 mm
        font_h = 3.175 if is_imp else 3.5    # 1/8" vs 3.5 mm

        if kind == "line":
            item = self.model.add_item(
                "line",
                points=[[round(cx - half_w, 4), cy], [round(cx + half_w, 4), cy]],
            )
        elif kind == "rectangle":
            item = self.model.add_item(
                "rectangle",
                x=round(cx - half_w, 4),
                y=round(cy - half_h, 4),
                width=round(half_w * 2.0, 4),
                height=round(half_h * 2.0, 4),
            )
        elif kind == "circle":
            item = self.model.add_item("circle", x=cx, y=cy, radius=radius)
        elif kind == "field":
            idx = len(self.model.fields) + 1
            field_def = self.model.add_field(label=f"Field_{idx}")
            item = self.model.add_item(
                "text",
                x=cx,
                y=cy,
                text=f"Field {idx}",
                field_id=field_def.id,
                font_size=font_h,
            )
        else:
            item = self.model.add_item("text", x=cx, y=cy, text="New text", font_size=font_h)
        self._mark_dirty()
        self._refresh_all(select_ids=[item.id])
        return item

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(self.model.snapshot())
        self.model.restore(self._undo_stack.pop())
        self._mark_dirty()
        self._update_info_label()
        self._refresh_all()

    def redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(self.model.snapshot())
        self.model.restore(self._redo_stack.pop())
        self._mark_dirty()
        self._update_info_label()
        self._refresh_all()

    def duplicate_selected(self) -> None:
        sel_ids = self.canvas.selected_item_ids()
        if not sel_ids:
            return
        self._push_undo()
        offset = self.canvas.grid_step_mm or 5.0
        clones = self.model.duplicate_items(sel_ids, offset_mm=(offset, offset))
        self._mark_dirty()
        self._refresh_all(select_ids=[c.id for c in clones])

    def delete_selected(self) -> None:
        sel_ids = self.canvas.selected_item_ids()
        if not sel_ids:
            return
        self._push_undo()
        self.model.remove_items(sel_ids)
        self._mark_dirty()
        self._refresh_all(select_ids=[])

    def open_page_setup(self) -> None:
        dialog = PageSetupDialog(self.model, self, preferences=self.preferences)
        if not _dialog_exec(dialog):
            return
        self._push_undo()
        name = dialog.name_edit.text().strip()
        if name:
            self.model.name = name
        self.model.width = float(dialog.width_mm)
        self.model.height = float(dialog.height_mm)
        self.model.orientation = "landscape" if self.model.width >= self.model.height else "portrait"
        self._mark_dirty()
        self._update_info_label()
        self._refresh_all()
        self.canvas.fit_page()

    def _on_canvas_items_moved(self, moved: List[Tuple[str, float, float]]) -> None:
        if not moved:
            return
        self._push_undo()
        moved_ids = []
        for item_id, dx, dy in moved:
            item = self.model.item_by_id(item_id)
            if item is not None:
                self.model.translate_item(item, dx, dy)
                moved_ids.append(item_id)
        self._mark_dirty()
        self._refresh_all(select_ids=moved_ids)

    def _on_canvas_geometry_edited(self, item_id: str, props: Dict[str, Any]) -> None:
        item = self.model.item_by_id(item_id)
        if item is None:
            return
        self._push_undo()
        for key, value in props.items():
            if hasattr(item, key):
                setattr(item, key, value)
        self._mark_dirty()
        self._refresh_all(select_ids=[item_id])

    def _on_nudge_requested(self, dx: float, dy: float) -> None:
        sel_ids = self.canvas.selected_item_ids()
        if not sel_ids:
            return
        self._push_undo()
        for item_id in sel_ids:
            item = self.model.item_by_id(item_id)
            if item is not None:
                self.model.translate_item(item, dx, dy)
        self._mark_dirty()
        self._refresh_all(select_ids=sel_ids)

    def _on_canvas_item_activated(self, item_id: str) -> None:
        """Double-clicking text on the canvas jumps straight to editing its Text cell."""
        if item_id not in self._row_item_ids:
            # Clear restrictive filters so the clicked item is visible in the table.
            self.type_filter.setCurrentIndex(0)
            self.search_edit.clear()
        if item_id in self._row_item_ids:
            row = self._row_item_ids.index(item_id)
            cell = self.properties.item(row, COL_TEXT)
            if cell is not None and (cell.flags() & QtCore.Qt.ItemIsEditable):
                self.properties.setCurrentCell(row, COL_TEXT)
                self.properties.scrollToItem(cell)
                self.properties.editItem(cell)

    def _filtered_items(self) -> List[TemplateItem]:
        _, mode = _TYPE_FILTERS[self.type_filter.currentIndex()]
        query = self.search_edit.text().strip().lower()
        result: List[TemplateItem] = []
        for item in self.model.items:
            if mode == "fields":
                if item.kind != "text" or not item.field_id:
                    continue
            elif mode != "all" and item.kind != mode:
                continue
            if query:
                field_label = self.model.field_label_for_item(item)
                haystack = " ".join(
                    [item.kind, item.text, field_label, item.font_family, item.stroke_color]
                ).lower()
                if query not in haystack:
                    continue
            result.append(item)
        return result

    def _refresh_inspector(self, select_ids: Optional[Sequence[str]] = None) -> None:
        ids = list(select_ids) if select_ids is not None else self.canvas.selected_item_ids()
        items = [self.model.item_by_id(i) for i in ids]
        valid = [it for it in items if it is not None]
        self.inspector.update_selection(self.model, valid, self.preferences)

    def _refresh_all(self, select_ids: Optional[Sequence[str]] = None) -> None:
        keep_ids = list(select_ids) if select_ids is not None else self.canvas.selected_item_ids()
        self.canvas.rebuild(self.model, preserve_selection=keep_ids)
        self._populate_table(select_ids=keep_ids)
        self._refresh_inspector(select_ids=keep_ids)
        self._update_action_states()
        self._update_status_bar()

    def _on_inspector_properties_changed(self, props: Dict[str, Any]) -> None:
        sel_ids = self.canvas.selected_item_ids()
        if not sel_ids or not props:
            return
        items = [self.model.item_by_id(i) for i in sel_ids]
        items = [it for it in items if it is not None]
        if not items:
            return

        snapshot = self.model.snapshot()
        changed = False
        for item in items:
            is_text = item.kind == "text"
            for key, value in props.items():
                if key == "text" and is_text:
                    if item.text != value:
                        item.text = value
                        changed = True
                elif key == "field_label" and is_text:
                    if self.model.field_label_for_item(item) != value:
                        self.model.set_item_field_label(item, value)
                        changed = True
                elif key == "field_autofill" and is_text:
                    if self.model.field_autofill_for_item(item) != value:
                        self.model.set_item_field_autofill(item, value)
                        changed = True
                elif key == "font_family" and is_text and value:
                    if item.font_family != value:
                        item.font_family = value
                        changed = True
                elif key == "font_size" and is_text and float(value) > 0:
                    val = round(float(value), 3)
                    if item.font_size != val:
                        item.font_size = val
                        changed = True
                elif key == "font_weight" and is_text:
                    if item.font_weight != value:
                        item.font_weight = value
                        changed = True
                elif key == "font_style" and is_text:
                    if item.font_style != value:
                        item.font_style = value
                        changed = True
                elif key == "alignment" and is_text:
                    if item.alignment != value:
                        item.alignment = value
                        changed = True
                elif key == "rotation" and is_text:
                    val = round(float(value), 3)
                    if item.rotation != val:
                        item.rotation = val
                        changed = True
                elif key == "x":
                    val = round(float(value), 4)
                    if item.kind == "line" and len(item.points) >= 2:
                        if item.points[0][0] != val:
                            item.points[0][0] = val
                            changed = True
                    elif item.kind == "polyline" and item.points:
                        dx = val - item.points[0][0]
                        if abs(dx) > 1e-6:
                            self.model.translate_item(item, dx, 0.0)
                            changed = True
                    elif item.x != val:
                        item.x = val
                        changed = True
                elif key == "y":
                    val = round(float(value), 4)
                    if item.kind == "line" and len(item.points) >= 2:
                        if item.points[0][1] != val:
                            item.points[0][1] = val
                            changed = True
                    elif item.kind == "polyline" and item.points:
                        dy = val - item.points[0][1]
                        if abs(dy) > 1e-6:
                            self.model.translate_item(item, 0.0, dy)
                            changed = True
                    elif item.y != val:
                        item.y = val
                        changed = True
                elif key == "x2" and item.kind == "line" and len(item.points) >= 2:
                    val = round(float(value), 4)
                    if item.points[1][0] != val:
                        item.points[1][0] = val
                        changed = True
                elif key == "y2" and item.kind == "line" and len(item.points) >= 2:
                    val = round(float(value), 4)
                    if item.points[1][1] != val:
                        item.points[1][1] = val
                        changed = True
                elif key == "width" and item.kind == "rectangle" and float(value) > 0:
                    val = round(float(value), 4)
                    if item.width != val:
                        item.width = val
                        changed = True
                elif key == "height" and item.kind == "rectangle" and float(value) > 0:
                    val = round(float(value), 4)
                    if item.height != val:
                        item.height = val
                        changed = True
                elif key == "radius" and item.kind == "circle" and float(value) > 0:
                    val = round(float(value), 4)
                    if item.radius != val:
                        item.radius = val
                        changed = True
                elif key == "stroke_width" and not is_text and float(value) > 0:
                    val = round(float(value), 3)
                    if item.stroke_width != val:
                        item.stroke_width = val
                        changed = True
                elif key == "line_style" and not is_text:
                    if item.line_style != value:
                        item.line_style = value
                        if value != "custom":
                            item.stroke_dasharray = ""
                        changed = True
                elif key == "stroke_dasharray" and not is_text:
                    if item.stroke_dasharray != value:
                        item.stroke_dasharray = value
                        changed = True
                elif key == "stroke_color":
                    color = QtGui.QColor(str(value))
                    if color.isValid() and item.stroke_color != color.name():
                        item.stroke_color = color.name()
                        changed = True
                elif key == "fill_color" and item.kind in ("rectangle", "circle"):
                    if str(value).lower() == "none":
                        if item.fill_color != "none":
                            item.fill_color = "none"
                            changed = True
                    else:
                        color = QtGui.QColor(str(value))
                        if color.isValid() and item.fill_color != color.name():
                            item.fill_color = color.name()
                            changed = True

        if not changed:
            self._refresh_inspector(select_ids=sel_ids)
            return

        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > 100:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._mark_dirty()
        self._refresh_all(select_ids=sel_ids)

    def _make_cell(self, text: str, editable: bool, item_id: Optional[str] = None) -> QtWidgets.QTableWidgetItem:
        cell = QtWidgets.QTableWidgetItem(text)
        if item_id is not None:
            cell.setData(QtCore.Qt.UserRole, item_id)
        if not editable:
            cell.setFlags(cell.flags() & ~QtCore.Qt.ItemIsEditable)
            if text == "—":
                cell.setForeground(QtGui.QBrush(QtGui.QColor("#777777")))
        return cell

    def _populate_table(self, select_ids: Optional[Sequence[str]] = None) -> None:
        keep_ids = set(select_ids if select_ids is not None else self.canvas.selected_item_ids())
        items = self._filtered_items()
        self._populating_table = True
        try:
            self._row_item_ids = [item.id for item in items]
            self.properties.setRowCount(len(items))
            for row, item in enumerate(items):
                self._fill_table_row(row, item)
            self.count_label.setText(f"{len(items)} / {len(self.model.items)}")
        finally:
            self._populating_table = False

        self._sync_table_selection_from_ids(keep_ids)

    def _fill_table_row(self, row: int, item: TemplateItem) -> None:
        is_text = item.kind == "text"
        is_rect = item.kind == "rectangle"
        is_line = item.kind == "line" and len(item.points) >= 2
        is_poly = item.kind == "polyline" and bool(item.points)
        is_circle = item.kind == "circle"

        field_label = self.model.field_label_for_item(item) if is_text else ""
        type_text = "field" if (is_text and field_label) else item.kind

        x_val = item.points[0][0] if (is_line or is_poly) else item.x
        y_val = item.points[0][1] if (is_line or is_poly) else item.y

        if is_rect:
            w_text, w_edit = format_length(item.width, self.preferences), True
            h_text, h_edit = format_length(item.height, self.preferences), True
        elif is_line:
            w_text, w_edit = format_length(item.points[1][0], self.preferences), True
            h_text, h_edit = format_length(item.points[1][1], self.preferences), True
        elif is_circle:
            w_text, w_edit = format_length(item.radius, self.preferences), True
            h_text, h_edit = "—", False
        elif is_poly:
            w_text, w_edit = f"{len(item.points)} pts", False
            h_text, h_edit = "—", False
        else:
            w_text, w_edit = "—", False
            h_text, h_edit = "—", False

        color_val = item.stroke_color or "#000000"
        color_cell = self._make_cell(color_val, editable=True)
        color_cell.setIcon(_make_color_icon(color_val))

        cells = [
            self._make_cell(type_text, editable=False, item_id=item.id),
            self._make_cell(item.text if is_text else "—", editable=is_text),
            self._make_cell(field_label if is_text else "—", editable=is_text),
            self._make_cell(format_length(x_val, self.preferences), editable=True),
            self._make_cell(format_length(y_val, self.preferences), editable=True),
            self._make_cell(w_text, editable=w_edit),
            self._make_cell(h_text, editable=h_edit),
            self._make_cell(format_length(item.font_size, self.preferences, fine=True) if is_text else "—", editable=is_text),
            self._make_cell(item.font_family if is_text else "—", editable=is_text),
            self._make_cell(item.font_weight if is_text else "—", editable=is_text),
            self._make_cell(getattr(item, "font_style", "normal") if is_text else "—", editable=is_text),
            self._make_cell(item.alignment if is_text else "—", editable=is_text),
            self._make_cell(f"{item.rotation:g}" if is_text else "—", editable=is_text),
            self._make_cell(format_length(item.stroke_width, self.preferences, fine=True) if not is_text else "—", editable=not is_text),
            self._make_cell(getattr(item, "line_style", "solid") if not is_text else "—", editable=not is_text),
            color_cell,
        ]
        for col, cell in enumerate(cells):
            self.properties.setItem(row, col, cell)

    def _sync_table_selection_from_ids(self, id_set: set) -> None:
        self._syncing_selection = True
        try:
            self.properties.clearSelection()
            first_row = None
            for row, item_id in enumerate(self._row_item_ids):
                if item_id in id_set:
                    self.properties.selectRow(row)
                    if first_row is None:
                        first_row = row
            if first_row is not None:
                self.properties.scrollToItem(
                    self.properties.item(first_row, 0),
                    QtWidgets.QAbstractItemView.PositionAtCenter,
                )
        finally:
            self._syncing_selection = False

    def _on_canvas_selection_changed(self, item_ids: List[str]) -> None:
        if self._syncing_selection:
            return
        self._sync_table_selection_from_ids(set(item_ids))
        self._refresh_inspector(select_ids=item_ids)
        self._update_action_states()
        self._update_status_bar()

    def _on_table_selection_changed(self) -> None:
        if self._syncing_selection or self._populating_table:
            return
        rows = sorted({idx.row() for idx in self.properties.selectedIndexes()})
        ids = [self._row_item_ids[r] for r in rows if 0 <= r < len(self._row_item_ids)]
        self._syncing_selection = True
        try:
            self.canvas.select_item_ids(ids, ensure_visible=bool(ids))
        finally:
            self._syncing_selection = False
        self._refresh_inspector(select_ids=ids)
        self._update_action_states()
        self._update_status_bar()

    def _on_table_item_changed(self, cell: QtWidgets.QTableWidgetItem) -> None:
        if self._populating_table:
            return
        row = cell.row()
        col = cell.column()
        if not (0 <= row < len(self._row_item_ids)):
            return
        item_id = self._row_item_ids[row]
        item = self.model.item_by_id(item_id)
        if item is None:
            return

        raw = cell.text().strip()
        snapshot = self.model.snapshot()
        try:
            self._apply_cell_edit(item, col, raw)
        except ValueError as exc:
            self.status_label.setText(f"Invalid value: {exc}")
            self._populating_table = True
            try:
                self._fill_table_row(row, item)
            finally:
                self._populating_table = False
            return

        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > 100:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._mark_dirty()

        self._populating_table = True
        try:
            self._fill_table_row(row, item)
        finally:
            self._populating_table = False
        keep_ids = self.canvas.selected_item_ids() or [item_id]
        self.canvas.rebuild(self.model, preserve_selection=keep_ids)
        self._refresh_inspector(select_ids=keep_ids)

    def _apply_cell_edit(self, item: TemplateItem, col: int, raw: str) -> None:
        if col == COL_TEXT and item.kind == "text":
            item.text = raw
            return
        if col == COL_FIELD and item.kind == "text":
            self.model.set_item_field_label(item, raw)
            return
        if col == COL_X:
            new_x = round(parse_length(raw, self.preferences), 4)
            if item.kind == "line" and len(item.points) >= 2:
                item.points[0][0] = new_x
            elif item.kind == "polyline" and item.points:
                dx = new_x - item.points[0][0]
                self.model.translate_item(item, dx, 0.0)
            else:
                item.x = new_x
            return
        if col == COL_Y:
            new_y = round(parse_length(raw, self.preferences), 4)
            if item.kind == "line" and len(item.points) >= 2:
                item.points[0][1] = new_y
            elif item.kind == "polyline" and item.points:
                dy = new_y - item.points[0][1]
                self.model.translate_item(item, 0.0, dy)
            else:
                item.y = new_y
            return
        if col == COL_W_X2_R:
            val = round(parse_length(raw, self.preferences), 4)
            if item.kind == "rectangle":
                if val <= 0:
                    raise ValueError("Width must be positive.")
                item.width = val
            elif item.kind == "line" and len(item.points) >= 2:
                item.points[1][0] = val
            elif item.kind == "circle":
                if val <= 0:
                    raise ValueError("Radius must be positive.")
                item.radius = val
            return
        if col == COL_H_Y2:
            val = round(parse_length(raw, self.preferences), 4)
            if item.kind == "rectangle":
                if val <= 0:
                    raise ValueError("Height must be positive.")
                item.height = val
            elif item.kind == "line" and len(item.points) >= 2:
                item.points[1][1] = val
            return
        if col == COL_FONT_SIZE and item.kind == "text":
            val = round(parse_length(raw, self.preferences), 3)
            if val <= 0:
                raise ValueError("Font size must be positive.")
            item.font_size = val
            return
        if col == COL_FONT and item.kind == "text":
            if not raw:
                raise ValueError("Font family cannot be empty.")
            item.font_family = raw
            return
        if col == COL_WEIGHT and item.kind == "text":
            weight = raw.lower()
            if weight not in ("normal", "bold"):
                raise ValueError("Weight must be 'normal' or 'bold'.")
            item.font_weight = weight
            return
        if col == COL_FONT_STYLE and item.kind == "text":
            style = raw.lower()
            if style not in ("normal", "italic"):
                raise ValueError("Style must be 'normal' or 'italic'.")
            item.font_style = style
            return
        if col == COL_ALIGN and item.kind == "text":
            align = raw.lower()
            if align not in ("left", "center", "right"):
                raise ValueError("Align must be 'left', 'center', or 'right'.")
            item.alignment = align
            return
        if col == COL_ROTATION and item.kind == "text":
            item.rotation = round(float(raw.replace("°", "").strip()), 3)
            return
        if col == COL_STROKE and item.kind != "text":
            val = round(parse_length(raw, self.preferences), 3)
            if val <= 0:
                raise ValueError("Line thickness must be positive.")
            item.stroke_width = val
            return
        if col == COL_LINE_STYLE and item.kind != "text":
            style = raw.lower()
            if style not in LINE_STYLES:
                raise ValueError(f"Line style must be one of: {', '.join(LINE_STYLES)}.")
            item.line_style = style
            if style != "custom":
                item.stroke_dasharray = ""
            return
        if col == COL_COLOR:
            color = QtGui.QColor(raw)
            if not color.isValid():
                raise ValueError("Enter a valid color such as #000000 or black.")
            item.stroke_color = color.name()
            return

    def _prompt_save_path(self) -> str:
        from .freecad_commands import get_last_template_dir

        default_dir = get_last_template_dir(self.document)
        default_name = os.path.basename(self.template_path) if self.template_path else f"{self.model.name}.svg"
        initial = os.path.join(default_dir, default_name)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save template as new", initial, "TechDraw SVG (*.svg)"
        )
        return path

    def save_current(self) -> bool:
        from .freecad_commands import (
            changed_field_keys,
            is_path_writable,
            model_field_states,
            refresh_matching_pages,
            save_template,
        )

        if self.template_path and is_path_writable(self.template_path):
            self.template_path = save_template(self.model, self.template_path, create_backup=True)
            current_states = model_field_states(self.model)
            reset_keys = changed_field_keys(self._original_field_states, current_states)
            refreshed = 0
            if self.document is not None:
                refreshed = refresh_matching_pages(
                    self.document,
                    self.template_path,
                    target_page=self.target_page,
                    original_field_states=self._original_field_states,
                    reset_field_keys=reset_keys,
                )
            self._original_field_states = current_states
            self.dirty = False
            self._update_window_title()
            self._update_info_label()
            if refreshed:
                self.status_label.setText(f"Saved template and refreshed {refreshed} sheet(s) in FreeCAD.")
            else:
                self.status_label.setText(f"Saved template: {os.path.basename(self.template_path)}")
            return True
        return self.save_as_new()

    def apply_changes(self):
        from .freecad_commands import (
            apply_to_document,
            changed_field_keys,
            is_path_writable,
            model_field_states,
        )

        if self.template_path and not is_path_writable(self.template_path):
            reply = QtWidgets.QMessageBox.question(
                self,
                "Save Writable Copy",
                "This template is in a read-only location.\nSave a copy to your template folder before applying?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            )
            if reply == QtWidgets.QMessageBox.Yes:
                if not self.save_as_new():
                    return

        if not self.document:
            if self.template_path:
                self.save_current()
            return

        current_states = model_field_states(self.model)
        reset_keys = changed_field_keys(self._original_field_states, current_states)
        updated = apply_to_document(
            self.model,
            self.document,
            target_page=self.target_page,
            template_path=self.template_path,
            original_field_states=self._original_field_states,
            reset_field_keys=reset_keys,
        )
        self._original_field_states = current_states
        self.dirty = False
        self._update_window_title()
        self.status_label.setText(f"Applied template to {updated} sheet(s) in FreeCAD.")

    def save_as_new(self) -> bool:
        path = self._prompt_save_path()
        if not path:
            return False
        from .freecad_commands import model_field_states, save_as_new

        self.template_path = save_as_new(self.model, path)
        self.model.name = os.path.splitext(os.path.basename(self.template_path))[0]
        self._original_field_states = model_field_states(self.model)
        self.dirty = False
        self._update_window_title()
        self._update_info_label()
        self.status_label.setText(f"Saved new template: {os.path.basename(self.template_path)}")
        return True

    def closeEvent(self, event):
        if not self.dirty:
            event.accept()
            return
        choice = QtWidgets.QMessageBox.question(
            self, "Unapplied changes", "Apply changes before closing?",
            QtWidgets.QMessageBox.Save | QtWidgets.QMessageBox.Discard | QtWidgets.QMessageBox.Cancel,
        )
        if choice == QtWidgets.QMessageBox.Save:
            self.apply_changes()
            event.accept()
        elif choice == QtWidgets.QMessageBox.Discard:
            event.accept()
        else:
            event.ignore()

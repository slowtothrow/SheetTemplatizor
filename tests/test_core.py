import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from freecad.sheettemplatizor import freecad_commands as fc_cmds
from freecad.sheettemplatizor.model import TemplateModel, dash_pattern_mm
from freecad.sheettemplatizor.svg_reader import (
    UnsupportedSVGError,
    _parse_path_polylines,
    from_svg,
    load_template_for_path,
)
from freecad.sheettemplatizor.svg_writer import to_svg
from freecad.sheettemplatizor.units import (
    UnitPreferences,
    format_length,
    grid_presets,
    nudge_steps_mm,
    parse_length,
)


class _FakeParamGroup:
    def __init__(self, store):
        self._store = store

    def GetString(self, key, default=""):
        return self._store.get(key, default)

    def SetString(self, key, value):
        self._store[key] = value


class CoreTests(unittest.TestCase):
    def test_apply_rejects_foreign_document_before_writing_template(self):
        document = types.SimpleNamespace(Name="First")
        page = types.SimpleNamespace(Document=types.SimpleNamespace(Name="Second"))
        with mock.patch.object(fc_cmds, "save_template") as save:
            with self.assertRaisesRegex(ValueError, "different document"):
                fc_cmds.apply_to_document(
                    TemplateModel(), document, target_page=page, template_path="template.svg"
                )
            save.assert_not_called()

    def test_selected_sheets_with_same_name_in_different_documents_stay_distinct(self):
        first = types.SimpleNamespace(
            TypeId="TechDraw::DrawPage", Name="Page",
            Document=types.SimpleNamespace(Name="First"),
        )
        second = types.SimpleNamespace(
            TypeId="TechDraw::DrawPage", Name="Page",
            Document=types.SimpleNamespace(Name="Second"),
        )
        self.assertEqual(fc_cmds.get_selected_sheets([first, second, first]), [first, second])

    def test_fractional_imperial_input(self):
        self.assertAlmostEqual(parse_length("1 1/2", UnitPreferences(system="Imperial")), 38.1)

    def test_round_trip_model_preserves_ids(self):
        model = TemplateModel()
        item = model.add_item("text", text="Title")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "template.json")
            model.save_json(path)
            loaded = TemplateModel.load_json(path)
        self.assertEqual(loaded.items[0].id, item.id)

    def test_svg_contains_supported_elements(self):
        model = TemplateModel()
        model.add_item("rectangle", width=20, height=10)
        model.add_item("text", text="Title")
        svg = to_svg(model)
        self.assertIn("<rect", svg)
        self.assertIn("Title", svg)

    def test_format_does_not_change_geometry(self):
        value = 25.4
        self.assertEqual(parse_length(format_length(value, UnitPreferences(system="Imperial")),
                                      UnitPreferences(system="Imperial")), value)

    def test_svg_reader_parses_techdraw_svg_and_roundtrips_editable_fields(self):
        svg = """<?xml version="1.0" encoding="UTF-8"?>
        <svg xmlns="http://www.w3.org/2000/svg"
             xmlns:freecad="https://www.freecad.org/wiki/index.php?title=Svg_Namespace"
             width="279.4mm" height="215.9mm" viewBox="0 0 279.4 215.9">
          <rect x="10" y="10" width="259.4" height="195.9" fill="none" stroke="#000"/>
          <path d="m160 205v-40h109" fill="none" stroke="#000"/>
          <line x1="10" y1="20" x2="50" y2="20" stroke="#000"/>
          <text x="168" y="180" font-family="sans-serif" freecad:editable="DrawingTitle">
            <tspan x="168" y="180" font-size="5mm">Main Title</tspan>
          </text>
        </svg>"""
        result = from_svg(svg, name="ANSI_Test")
        model = result.model
        self.assertAlmostEqual(model.width, 279.4, places=2)
        self.assertAlmostEqual(model.height, 215.9, places=2)
        kinds = [item.kind for item in model.items]
        self.assertEqual(kinds, ["rectangle", "polyline", "line", "text"])
        self.assertEqual(len(model.fields), 1)
        self.assertEqual(model.fields[0].label, "DrawingTitle")
        text_item = model.items[-1]
        self.assertEqual(text_item.text, "Main Title")
        self.assertEqual(text_item.field_id, model.fields[0].id)

        written = to_svg(model)
        self.assertIn('freecad:editable="DrawingTitle"', written)
        reparsed = from_svg(written, name="ANSI_Test")
        self.assertEqual(reparsed.model.fields[0].label, "DrawingTitle")
        self.assertEqual(reparsed.model.items[-1].text, "Main Title")

    def test_svg_with_entity_declarations_is_refused(self):
        svg = """<?xml version="1.0"?>
        <!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>
        <svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm"><text>&b;</text></svg>"""
        with self.assertRaises(UnsupportedSVGError):
            from_svg(svg)

    def test_malformed_path_stops_at_error_instead_of_failing(self):
        # Mirrors FreeCAD 26.3's Catalan ISO templates, which contain "670..5".
        polylines, _ = _parse_path_polylines("m 0,0 10,0 m 1179,670..5 h 5")
        self.assertEqual(polylines, [[(0.0, 0.0), (10.0, 0.0)]])

    def test_load_template_for_path_prefers_sidecar_json(self):
        model = TemplateModel(name="CustomSheet", width=420.0, height=297.0)
        rect = model.add_item("rectangle", x=5.0, y=5.0, width=410.0, height=287.0)
        with tempfile.TemporaryDirectory() as folder:
            svg_path = fc_cmds.save_template(model, os.path.join(folder, "CustomSheet.svg"), create_backup=False)
            loaded = load_template_for_path(svg_path)
            self.assertEqual(loaded.source_kind, "json")
            self.assertEqual(loaded.model.items[0].id, rect.id)
            self.assertAlmostEqual(loaded.model.width, 420.0)

    def test_tree_selection_resolves_page_and_template_child(self):
        page = types.SimpleNamespace(Name="Page", Label="Sheet 1", TypeId="TechDraw::DrawPage", Template=None)
        tpl = types.SimpleNamespace(Name="Template", TypeId="TechDraw::DrawSVGTemplate", InList=[page], Template="")
        page.Template = tpl
        other = types.SimpleNamespace(Name="Box", TypeId="Part::Box")

        self.assertEqual(fc_cmds.get_selected_sheets([page]), [page])
        self.assertEqual(fc_cmds.get_selected_sheets([tpl]), [page])
        self.assertEqual(fc_cmds.get_selected_sheets([page, tpl]), [page])
        self.assertEqual(fc_cmds.get_selected_sheets([other]), [])

    def test_last_template_dir_persists_across_saves_and_sheet_loads(self):
        param_stores = {}

        def fake_param_get(group):
            return _FakeParamGroup(param_stores.setdefault(group, {}))

        with tempfile.TemporaryDirectory() as dir_a, tempfile.TemporaryDirectory() as dir_b:
            fake_fc = types.SimpleNamespace(ParamGet=fake_param_get)
            with mock.patch.object(fc_cmds, "FreeCAD", fake_fc):
                model = TemplateModel(name="MyTpl")
                svg_a = fc_cmds.save_template(model, os.path.join(dir_a, "MyTpl.svg"), create_backup=False)
                self.assertEqual(fc_cmds.get_last_template_dir(), os.path.normpath(dir_a))

                svg_b = fc_cmds.save_template(model, os.path.join(dir_b, "Other.svg"), create_backup=False)
                self.assertEqual(fc_cmds.get_last_template_dir(), os.path.normpath(dir_b))

                # Opening a sheet referencing dir_a updates last template dir to dir_a
                tpl_obj = types.SimpleNamespace(Template=svg_a, PageResult="", Width=297.0, Height=210.0)
                page_obj = types.SimpleNamespace(Name="Page", Label="Page", TypeId="TechDraw::DrawPage", Template=tpl_obj)
                loaded_model, loaded_path, _ = fc_cmds.load_sheet_template(page_obj)
                self.assertEqual(loaded_path, svg_a)
                self.assertEqual(loaded_model.name, "MyTpl")
                self.assertEqual(fc_cmds.get_last_template_dir(), os.path.normpath(dir_a))

    def test_parse_length_accepts_metric_suffixes(self):
        prefs = UnitPreferences(system="Metric", metric_unit="mm")
        self.assertAlmostEqual(parse_length("1036.99 mm", prefs), 1036.99)
        self.assertAlmostEqual(parse_length("12.5 cm", prefs), 125.0)
        self.assertAlmostEqual(parse_length('2"', prefs), 50.8)

    def test_model_editing_helpers_and_undo_snapshot(self):
        model = TemplateModel(name="Sheet")
        rect = model.add_item("rectangle", x=10.0, y=20.0, width=50.0, height=30.0)
        line = model.add_item("line", points=[[0.0, 0.0], [10.0, 10.0]])
        text = model.add_item("text", x=5.0, y=5.0, text="Title")

        snap = model.snapshot()

        model.translate_item(rect, 5.0, -2.5)
        model.translate_item(line, 10.0, 10.0)
        self.assertAlmostEqual(rect.x, 15.0)
        self.assertAlmostEqual(rect.y, 17.5)
        self.assertEqual(line.points, [[10.0, 10.0], [20.0, 20.0]])

        model.set_item_field_label(text, "DrawingTitle")
        self.assertEqual(model.field_label_for_item(text), "DrawingTitle")
        model.set_item_field_label(text, "MainTitle")
        self.assertEqual(model.field_label_for_item(text), "MainTitle")
        self.assertEqual(len(model.fields), 1)

        clones = model.duplicate_items([rect.id, text.id], offset_mm=(3.0, 4.0))
        self.assertEqual(len(clones), 2)
        self.assertAlmostEqual(clones[0].x, 18.0)
        self.assertEqual(model.field_label_for_item(clones[1]), "MainTitle_copy")

        removed = model.remove_items([c.id for c in clones])
        self.assertEqual(removed, 2)
        self.assertEqual(len(model.fields), 1)

        model.restore(snap)
        self.assertEqual(len(model.items), 3)
        self.assertAlmostEqual(model.item_by_id(rect.id).x, 10.0)
        self.assertEqual(len(model.fields), 0)

    def test_svg_writer_uses_unitless_font_size_for_techdraw_fidelity(self):
        model = TemplateModel(name="ANSI_B", width=431.8, height=279.4)
        fld = model.add_field(label="DrawingTitle1", autofill="title")
        model.add_item(
            "text",
            x=314.0,
            y=218.0,
            text="Drawing Title 1",
            field_id=fld.id,
            font_family="Arial",
            font_size=5.242,
            font_weight="bold",
            font_style="italic",
            alignment="center",
            stroke_color="#112233",
        )
        svg = to_svg(model)
        # Must NOT have 'mm' suffix on font-size (QSvgRenderer scales mm by 3.78x inside mm viewBox)
        self.assertNotIn("5.242mm", svg)
        self.assertIn('font-size="5.242"', svg)
        self.assertIn('font-family="Arial"', svg)
        self.assertIn('font-weight="bold"', svg)
        self.assertIn('font-style="italic"', svg)
        self.assertIn('text-anchor="middle"', svg)
        self.assertIn('fill="#112233"', svg)
        self.assertIn('freecad:editable="DrawingTitle1"', svg)
        self.assertIn('freecad:autofill="title"', svg)

        reparsed = from_svg(svg, name="ANSI_B").model
        self.assertEqual(len(reparsed.items), 1)
        t = reparsed.items[0]
        self.assertAlmostEqual(t.font_size, 5.242, places=3)
        self.assertEqual(t.font_family, "Arial")
        self.assertEqual(t.font_weight, "bold")
        self.assertEqual(t.font_style, "italic")
        self.assertEqual(t.alignment, "center")
        self.assertEqual(t.stroke_color, "#112233")
        self.assertEqual(reparsed.field_autofill_for_item(t), "title")

    def test_line_styles_and_inherited_group_styles_roundtrip(self):
        model = TemplateModel(width=297.0, height=210.0)
        model.add_item(
            "line",
            points=[[10.0, 10.0], [100.0, 10.0]],
            stroke_width=0.5,
            stroke_color="#cc0000",
            line_style="dashed",
        )
        model.add_item(
            "rectangle",
            x=20.0,
            y=20.0,
            width=40.0,
            height=20.0,
            stroke_width=0.35,
            stroke_color="#0055aa",
            line_style="dash-dot",
            fill_color="#eeeeee",
        )
        svg = to_svg(model)
        self.assertIn("stroke-dasharray=", svg)
        self.assertIn('fill="#eeeeee"', svg)

        reparsed = from_svg(svg).model
        self.assertEqual(reparsed.items[0].line_style, "dashed")
        self.assertEqual(reparsed.items[0].stroke_color, "#cc0000")
        self.assertAlmostEqual(reparsed.items[0].stroke_width, 0.5, places=3)
        self.assertEqual(reparsed.items[1].line_style, "dash-dot")
        self.assertEqual(reparsed.items[1].fill_color, "#eeeeee")

        # Inherited group styles + non-1:1 pixel viewBox must not double-scale font/stroke
        px_svg = """<svg xmlns="http://www.w3.org/2000/svg"
                         width="431.8mm" height="279.4mm" viewBox="0 0 1632 1056">
          <g stroke="#222222" stroke-width="1.88976" font-family="Verdana" font-size="18.8976" fill="#334455">
            <line x1="0" y1="0" x2="377.9527" y2="0"/>
            <text x="37.7953" y="75.5906">Scaled</text>
          </g>
        </svg>"""
        px_model = from_svg(px_svg).model
        self.assertAlmostEqual(px_model.items[0].stroke_width, 0.5, places=2)
        self.assertEqual(px_model.items[0].stroke_color, "#222222")
        self.assertAlmostEqual(px_model.items[1].font_size, 5.0, places=2)
        self.assertEqual(px_model.items[1].font_family, "Verdana")
        self.assertEqual(px_model.items[1].stroke_color, "#334455")

    def test_unit_formatting_edge_cases_grid_presets_and_persistence(self):
        imp_frac = UnitPreferences(system="Imperial", imperial_mode="fractional")
        imp_dec = UnitPreferences(system="Imperial", imperial_mode="decimal")
        met_cm = UnitPreferences(system="Metric", metric_unit="cm")
        met_mm = UnitPreferences(system="Metric", metric_unit="mm")

        # Negative fractional imperial round-trip, whole-number carry, and standard binary fractions
        self.assertEqual(format_length(-38.1, imp_frac), '-1 1/2"')
        self.assertAlmostEqual(parse_length('-1 1/2"', imp_frac), -38.1, places=3)
        self.assertEqual(format_length(25.4 * 1.999, imp_frac), '2"')
        self.assertEqual(format_length(0.932, imp_frac, fine=True), '1/32"')

        # Fine lengths (stroke width 0.25 mm) never collapse to zero in any unit mode
        self.assertEqual(format_length(0.25, met_cm, fine=True), "0.025 cm")
        self.assertEqual(format_length(0.25, imp_dec, fine=True), '0.010"')
        self.assertNotEqual(format_length(0.25, imp_frac, fine=True), '0"')

        # Unit-native grid presets and nudge steps
        self.assertTrue(all(lbl.endswith("mm") for lbl, _ in grid_presets(met_mm)))
        self.assertTrue(all(lbl.endswith("cm") for lbl, _ in grid_presets(met_cm)))
        self.assertTrue(all(lbl.endswith('"') for lbl, _ in grid_presets(imp_dec)))
        self.assertTrue(all(lbl.endswith('"') for lbl, _ in grid_presets(imp_frac)))
        self.assertAlmostEqual(grid_presets(imp_frac)[2][1], 6.35, places=4)  # 1/4" = 6.35 mm
        self.assertAlmostEqual(nudge_steps_mm(imp_frac)[0], 25.4 / 16.0, places=4)

        # Unit preferences persistence
        param_stores = {}

        def fake_param_get(group):
            return _FakeParamGroup(param_stores.setdefault(group, {}))

        fake_fc = types.SimpleNamespace(ParamGet=fake_param_get)
        with mock.patch.object(fc_cmds, "FreeCAD", fake_fc):
            fc_cmds.set_unit_preferences(imp_frac)
            loaded = fc_cmds.get_unit_preferences()
            self.assertEqual(loaded.system, "Imperial")
            self.assertEqual(loaded.imperial_mode, "fractional")

    def test_same_path_reload_clears_template_and_preserves_custom_editable_texts(self):
        class _FakeTemplate:
            def __init__(self, path):
                self._path = path
                self.history = []
                self.EditableTexts = {
                    "Title": "Custom Sheet Title",
                    "Company": "Old Company",
                    "Field_1": "1/1",
                }
                self.touched = 0

            @property
            def Template(self):
                return self._path

            @Template.setter
            def Template(self, value):
                self.history.append(value)
                self._path = value
                if value:
                    # Simulate FreeCAD reloading fresh defaults from SVG on non-empty path
                    self.EditableTexts = {
                        "Title": "Default Title",
                        "Company": "New Company",
                        "Field_1": "Project Name",
                    }

            def touch(self):
                self.touched += 1

        with tempfile.TemporaryDirectory() as folder:
            svg_path = os.path.join(folder, "same_path.svg")
            model = TemplateModel(name="SamePath", width=297.0, height=210.0)
            model.add_item("rectangle", x=5.0, y=5.0, width=287.0, height=200.0, line_style="dashed")
            fc_cmds.save_template(model, svg_path, create_backup=False)

            tpl = _FakeTemplate(svg_path)
            page = types.SimpleNamespace(Name="Page", Label="Page", TypeId="TechDraw::DrawPage", Template=tpl)
            doc = types.SimpleNamespace(Objects=[page], recompute_calls=0)
            doc.recompute = lambda: setattr(doc, "recompute_calls", doc.recompute_calls + 1)

            orig_states = {
                "Title": ("Default Title", ""),
                "Company": ("Old Company", ""),
                "Field_1": ("Project Name", "sheet"),
            }
            cur_states = {
                "Title": ("Default Title", ""),
                "Company": ("New Company", ""),
                "Field_1": ("Project Name", ""),
            }
            reset_keys = fc_cmds.changed_field_keys(orig_states, cur_states)
            self.assertEqual(reset_keys, {"Company", "Field_1"})

            refreshed = fc_cmds.refresh_matching_pages(
                doc,
                svg_path,
                target_page=page,
                original_field_states=orig_states,
                reset_field_keys=reset_keys,
            )
            self.assertEqual(refreshed, 1)
            # Must clear Template to "" before reassigning same path
            self.assertEqual(tpl.history, ["", svg_path])
            # Sheet-customized untouched Title preserved; edited Company updated; Field_1 cleared from "1/1" -> "Project Name"
            self.assertEqual(tpl.EditableTexts["Title"], "Custom Sheet Title")
            self.assertEqual(tpl.EditableTexts["Company"], "New Company")
            self.assertEqual(tpl.EditableTexts["Field_1"], "Project Name")
            self.assertEqual(doc.recompute_calls, 1)


if __name__ == "__main__":
    unittest.main()

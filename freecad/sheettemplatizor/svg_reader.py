# SPDX-License-Identifier: MIT
"""TechDraw SVG and sidecar JSON template reader."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
import re
from typing import List, Optional, Tuple
# Parsing is guarded against entity expansion by _parse_svg_root.
import xml.etree.ElementTree as ET  # nosec B405

from .model import TemplateModel, classify_dasharray, parse_dasharray_mm

SVG_NS = "http://www.w3.org/2000/svg"
FREECAD_NS = "https://www.freecad.org/wiki/index.php?title=Svg_Namespace"

_LENGTH_RE = re.compile(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z%]*)\s*$")
_TRANSFORM_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
_NUM_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvZzCcSsQqTtAa]|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_PATH_ARITY = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}

_IGNORED_TAGS = {
    "metadata",
    "defs",
    "title",
    "desc",
    "namedview",
    "style",
    "clipPath",
    "linearGradient",
    "radialGradient",
    "pattern",
    "mask",
}

# 2D affine matrix represented as (a, b, c, d, e, f):
#   x' = a*x + c*y + e
#   y' = b*x + d*y + f
Matrix = Tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


@dataclass
class ImportResult:
    model: TemplateModel
    warnings: List[str] = field(default_factory=list)
    source_kind: str = "svg"


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _parse_length_mm(raw: Optional[str], default: float = 0.0, unit_scale_mm: float = 1.0) -> float:
    if raw is None:
        return default
    match = _LENGTH_RE.match(raw)
    if not match:
        return default
    value = float(match.group(1))
    unit = match.group(2).lower()
    if unit == "mm":
        return value
    if unit == "cm":
        return value * 10.0
    if unit == "in":
        return value * 25.4
    if unit == "pt":
        return value * 25.4 / 72.0
    if unit == "pc":
        return value * 25.4 / 6.0
    if unit == "px":
        return value * unit_scale_mm
    return value * unit_scale_mm


def _parse_float(raw: Optional[str], default: float = 0.0) -> float:
    if raw is None:
        return default
    match = _NUM_RE.search(raw)
    return float(match.group(0)) if match else default


def _parse_style(style_attr: Optional[str]) -> dict:
    result = {}
    if not style_attr:
        return result
    for chunk in style_attr.split(";"):
        if ":" not in chunk:
            continue
        key, val = chunk.split(":", 1)
        key = key.strip().lower()
        val = val.strip()
        if key:
            result[key] = val
    return result


def _mat_mul(m1: Matrix, m2: Matrix) -> Matrix:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_matrix(m: Matrix, x: float, y: float) -> Tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _parse_transform(attr: Optional[str]) -> Matrix:
    if not attr:
        return IDENTITY
    result = IDENTITY
    for match in _TRANSFORM_RE.finditer(attr):
        op = match.group(1).lower()
        nums = [float(n) for n in _NUM_RE.findall(match.group(2))]
        step = IDENTITY
        if op == "translate" and nums:
            tx = nums[0]
            ty = nums[1] if len(nums) > 1 else 0.0
            step = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif op == "scale" and nums:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            step = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif op == "rotate" and nums:
            rad = math.radians(nums[0])
            cos_a = math.cos(rad)
            sin_a = math.sin(rad)
            rot = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                step = _mat_mul(
                    (1.0, 0.0, 0.0, 1.0, cx, cy),
                    _mat_mul(rot, (1.0, 0.0, 0.0, 1.0, -cx, -cy)),
                )
            else:
                step = rot
        elif op == "matrix" and len(nums) >= 6:
            step = (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5])
        result = _mat_mul(result, step)
    return result


def _matrix_rotation_deg(m: Matrix) -> float:
    a, b, _, _, _, _ = m
    deg = math.degrees(math.atan2(b, a))
    return 0.0 if abs(deg) < 1e-4 else round(deg, 3)


def _matrix_scale(m: Matrix) -> Tuple[float, float]:
    a, b, c, d, _, _ = m
    return (math.hypot(a, b), math.hypot(c, d))


def _parse_points(raw: str) -> List[Tuple[float, float]]:
    nums = [float(n) for n in _NUM_RE.findall(raw or "")]
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def _parse_path_polylines(d_attr: str) -> Tuple[List[List[Tuple[float, float]]], bool]:
    """Parse straight-segment SVG path commands (M/L/H/V/Z). Returns (polylines, had_curves)."""
    tokens = _PATH_TOKEN_RE.findall(d_attr or "")
    idx = 0
    cmd = ""
    cx = cy = 0.0
    start_x = start_y = 0.0
    current: List[Tuple[float, float]] = []
    polylines: List[List[Tuple[float, float]]] = []
    had_curves = False

    def flush():
        nonlocal current
        if len(current) >= 2:
            polylines.append(current)
        current = []

    def is_cmd(tok: str) -> bool:
        return len(tok) == 1 and tok.isalpha()

    while idx < len(tokens):
        tok = tokens[idx]
        if is_cmd(tok):
            cmd = tok
            idx += 1
            if cmd in ("Z", "z"):
                if current and (cx != start_x or cy != start_y):
                    current.append((start_x, start_y))
                cx, cy = start_x, start_y
                flush()
                continue
        if not cmd:
            break
        # Malformed data (e.g. "670..5" splits into two numbers) stops the path at the error,
        # matching how browsers and TechDraw render it, instead of failing the whole template.
        arity = _PATH_ARITY.get(cmd.upper())
        if arity is None:
            idx += 1
            continue
        operands = tokens[idx : idx + arity]
        if len(operands) < arity or any(is_cmd(op) for op in operands):
            break

        if cmd in ("M", "m"):
            if idx + 1 >= len(tokens):
                break
            x = float(tokens[idx])
            y = float(tokens[idx + 1])
            idx += 2
            if cmd == "m":
                x += cx
                y += cy
            flush()
            cx, cy = x, y
            start_x, start_y = x, y
            current = [(cx, cy)]
            cmd = "L" if cmd == "M" else "l"
        elif cmd in ("L", "l"):
            if idx + 1 >= len(tokens):
                break
            x = float(tokens[idx])
            y = float(tokens[idx + 1])
            idx += 2
            if cmd == "l":
                x += cx
                y += cy
            cx, cy = x, y
            current.append((cx, cy))
        elif cmd in ("H", "h"):
            x = float(tokens[idx])
            idx += 1
            if cmd == "h":
                x += cx
            cx = x
            current.append((cx, cy))
        elif cmd in ("V", "v"):
            y = float(tokens[idx])
            idx += 1
            if cmd == "v":
                y += cy
            cy = y
            current.append((cx, cy))
        elif cmd in ("C", "c"):
            had_curves = True
            if idx + 5 >= len(tokens):
                break
            x = float(tokens[idx + 4])
            y = float(tokens[idx + 5])
            idx += 6
            if cmd == "c":
                x += cx
                y += cy
            cx, cy = x, y
            current.append((cx, cy))
        elif cmd in ("S", "s", "Q", "q"):
            had_curves = True
            if idx + 3 >= len(tokens):
                break
            x = float(tokens[idx + 2])
            y = float(tokens[idx + 3])
            idx += 4
            if cmd in ("s", "q"):
                x += cx
                y += cy
            cx, cy = x, y
            current.append((cx, cy))
        elif cmd in ("T", "t"):
            had_curves = True
            if idx + 1 >= len(tokens):
                break
            x = float(tokens[idx])
            y = float(tokens[idx + 1])
            idx += 2
            if cmd == "t":
                x += cx
                y += cy
            cx, cy = x, y
            current.append((cx, cy))
        elif cmd in ("A", "a"):
            had_curves = True
            if idx + 6 >= len(tokens):
                break
            x = float(tokens[idx + 5])
            y = float(tokens[idx + 6])
            idx += 7
            if cmd == "a":
                x += cx
                y += cy
            cx, cy = x, y
            current.append((cx, cy))
        else:
            idx += 1

    flush()
    return polylines, had_curves


def _freecad_attr(element: ET.Element, name: str) -> Optional[str]:
    for key, value in element.attrib.items():
        if key == f"{{{FREECAD_NS}}}{name}" or key.endswith(f"}}{name}") or key == f"freecad:{name}":
            return value
    return None


def _editable_attr(element: ET.Element) -> Optional[str]:
    return _freecad_attr(element, "editable")


def _autofill_attr(element: ET.Element) -> str:
    return (_freecad_attr(element, "autofill") or "").strip()


_INHERITED_STYLE_KEYS = (
    "stroke",
    "stroke-width",
    "stroke-dasharray",
    "fill",
    "font-family",
    "font-size",
    "font-weight",
    "font-style",
    "text-anchor",
)


def _merge_style(parent_style: dict, element: ET.Element) -> dict:
    merged = dict(parent_style)
    for key in _INHERITED_STYLE_KEYS:
        if key in element.attrib:
            merged[key] = element.attrib[key].strip()
    inline = _parse_style(element.attrib.get("style"))
    for key in _INHERITED_STYLE_KEYS:
        if key in inline:
            merged[key] = inline[key]
    return merged


def _extract_text_content(element: ET.Element) -> str:
    parts: List[str] = []
    if element.text and element.text.strip():
        parts.append(element.text.strip())
    for child in element:
        if _local_tag(child.tag) == "tspan":
            child_text = _extract_text_content(child)
            if child_text:
                parts.append(child_text)
        if child.tail and child.tail.strip():
            parts.append(child.tail.strip())
    return " ".join(parts).strip()


def _text_attr(element: ET.Element, attr: str, style: dict, default: Optional[str] = None) -> Optional[str]:
    val = element.attrib.get(attr)
    if val is not None:
        return val
    inline = _parse_style(element.attrib.get("style"))
    val = inline.get(attr.lower())
    if val is not None:
        return val
    for child in element:
        if _local_tag(child.tag) == "tspan":
            if attr in child.attrib:
                return child.attrib[attr]
            child_style = _parse_style(child.attrib.get("style"))
            if attr.lower() in child_style:
                return child_style[attr.lower()]
    val = style.get(attr.lower())
    if val is not None:
        return val
    return default


def _parse_line_style(raw_dasharray: Optional[str], scale_mm: float) -> Tuple[str, str]:
    if not raw_dasharray or raw_dasharray.strip().lower() == "none":
        return "solid", ""
    raw_nums = parse_dasharray_mm(raw_dasharray)
    if not raw_nums:
        return "solid", ""
    scaled = [round(v * scale_mm, 3) for v in raw_nums]
    style = classify_dasharray(scaled)
    formatted = ",".join(f"{v:.3f}".rstrip("0").rstrip(".") or "0" for v in scaled)
    return style, formatted


class UnsupportedSVGError(ValueError):
    """Raised for SVG content that SheetTemplatizor refuses to parse."""


def _parse_svg_root(svg_text: str) -> ET.Element:
    # Entity declarations enable "billion laughs" expansion attacks and are never used by
    # TechDraw templates, so refuse them before handing the text to the XML parser.
    if "<!ENTITY" in svg_text:
        raise UnsupportedSVGError(
            "This SVG declares XML entities, which SheetTemplatizor does not support. "
            "Re-save it as a plain SVG (for example, Inkscape's 'Plain SVG') and try again."
        )
    return ET.fromstring(svg_text)  # nosec B314


def from_svg(svg_text: str, name: str = "Untitled template") -> ImportResult:
    """Parse a TechDraw SVG string into a TemplateModel plus any import warnings."""
    root = _parse_svg_root(svg_text)
    warnings: List[str] = []

    raw_w = root.attrib.get("width")
    raw_h = root.attrib.get("height")
    vb_nums = [float(n) for n in _NUM_RE.findall(root.attrib.get("viewBox", ""))]

    # Default px-to-mm when width/height lack units: 25.4/96 unless viewBox matches mm.
    px_to_mm = 25.4 / 96.0
    if raw_w and raw_h:
        width_mm = _parse_length_mm(raw_w, default=297.0, unit_scale_mm=px_to_mm)
        height_mm = _parse_length_mm(raw_h, default=210.0, unit_scale_mm=px_to_mm)
    elif len(vb_nums) == 4:
        width_mm, height_mm = vb_nums[2], vb_nums[3]
    else:
        width_mm, height_mm = 297.0, 210.0

    if len(vb_nums) == 4 and vb_nums[2] > 0 and vb_nums[3] > 0:
        vx, vy, vw, vh = vb_nums
        sx = width_mm / vw
        sy = height_mm / vh
        root_matrix: Matrix = (sx, 0.0, 0.0, sy, -vx * sx, -vy * sy)
        unit_scale_mm = (sx + sy) / 2.0
    else:
        root_matrix = IDENTITY
        unit_scale_mm = 1.0

    orientation = "landscape" if width_mm >= height_mm else "portrait"
    model = TemplateModel(
        name=name,
        width=round(width_mm, 4),
        height=round(height_mm, 4),
        orientation=orientation,
    )
    fields_by_label = {}

    def get_or_create_field(label: str, autofill: str = "") -> str:
        if label not in fields_by_label:
            definition = model.add_field(label=label, autofill=autofill)
            fields_by_label[label] = definition.id
        elif autofill:
            definition = model.field_by_id(fields_by_label[label])
            if definition is not None and not definition.autofill:
                definition.autofill = autofill
        return fields_by_label[label]

    def walk(node: ET.Element, parent_matrix: Matrix, parent_style: dict) -> None:
        tag = _local_tag(node.tag)
        if tag in _IGNORED_TAGS:
            return
        local_matrix = _parse_transform(node.attrib.get("transform"))
        ctm = _mat_mul(parent_matrix, local_matrix)
        eff_style = _merge_style(parent_style, node)

        if tag in ("svg", "g", "a", "switch"):
            for child in node:
                walk(child, ctm, eff_style)
            return

        sx_ctm, sy_ctm = _matrix_scale(ctm)
        ctm_scale = (sx_ctm + sy_ctm) / 2.0
        raw_sw = eff_style.get("stroke-width")
        stroke_width = (
            round(max(_parse_length_mm(raw_sw, default=0.25, unit_scale_mm=ctm_scale), 0.05), 3)
            if raw_sw
            else 0.25
        )
        raw_stroke = eff_style.get("stroke") or "#000000"
        if raw_stroke.lower() == "none":
            raw_stroke = "#000000"

        line_style, dasharray_str = _parse_line_style(eff_style.get("stroke-dasharray"), ctm_scale)
        raw_fill = eff_style.get("fill") or "none"
        shape_fill = "none" if raw_fill.lower() in ("none", "transparent") else raw_fill

        if tag == "rect":
            x = _parse_float(node.attrib.get("x"), 0.0)
            y = _parse_float(node.attrib.get("y"), 0.0)
            w = _parse_float(node.attrib.get("width"), 0.0)
            h = _parse_float(node.attrib.get("height"), 0.0)
            x0, y0 = _apply_matrix(ctm, x, y)
            x1, y1 = _apply_matrix(ctm, x + w, y + h)
            rx = min(x0, x1)
            ry = min(y0, y1)
            rw = abs(x1 - x0)
            rh = abs(y1 - y0)
            model.add_item(
                "rectangle",
                x=round(rx, 4),
                y=round(ry, 4),
                width=round(rw, 4),
                height=round(rh, 4),
                stroke_width=stroke_width,
                stroke_color=raw_stroke,
                line_style=line_style,
                stroke_dasharray=dasharray_str if line_style == "custom" else "",
                fill_color=shape_fill,
            )
            return

        if tag == "line":
            x1 = _parse_float(node.attrib.get("x1"), 0.0)
            y1 = _parse_float(node.attrib.get("y1"), 0.0)
            x2 = _parse_float(node.attrib.get("x2"), 0.0)
            y2 = _parse_float(node.attrib.get("y2"), 0.0)
            p1 = _apply_matrix(ctm, x1, y1)
            p2 = _apply_matrix(ctm, x2, y2)
            model.add_item(
                "line",
                points=[[round(p1[0], 4), round(p1[1], 4)], [round(p2[0], 4), round(p2[1], 4)]],
                stroke_width=stroke_width,
                stroke_color=raw_stroke,
                line_style=line_style,
                stroke_dasharray=dasharray_str if line_style == "custom" else "",
            )
            return

        if tag in ("polyline", "polygon"):
            pts = _parse_points(node.attrib.get("points", ""))
            if pts:
                if tag == "polygon" and len(pts) >= 3 and pts[0] != pts[-1]:
                    pts.append(pts[0])
                mapped = [[round(px, 4), round(py, 4)] for px, py in (_apply_matrix(ctm, x, y) for x, y in pts)]
                kind = "line" if len(mapped) == 2 else "polyline"
                model.add_item(
                    kind,
                    points=mapped,
                    stroke_width=stroke_width,
                    stroke_color=raw_stroke,
                    line_style=line_style,
                    stroke_dasharray=dasharray_str if line_style == "custom" else "",
                )
            return

        if tag in ("circle", "ellipse"):
            cx = _parse_float(node.attrib.get("cx"), 0.0)
            cy = _parse_float(node.attrib.get("cy"), 0.0)
            sx, sy = _matrix_scale(ctm)
            if tag == "circle":
                r = _parse_float(node.attrib.get("r"), 0.0)
                radius = r * (sx + sy) / 2.0
            else:
                rx = _parse_float(node.attrib.get("rx"), 0.0) * sx
                ry = _parse_float(node.attrib.get("ry"), 0.0) * sy
                radius = (rx + ry) / 2.0
                if abs(rx - ry) > 0.25:
                    warnings.append(f"Ellipse '{node.attrib.get('id', '')}' approximated as circle.")
            mx, my = _apply_matrix(ctm, cx, cy)
            model.add_item(
                "circle",
                x=round(mx, 4),
                y=round(my, 4),
                radius=round(radius, 4),
                stroke_width=stroke_width,
                stroke_color=raw_stroke,
                line_style=line_style,
                stroke_dasharray=dasharray_str if line_style == "custom" else "",
                fill_color=shape_fill,
            )
            return

        if tag == "path":
            polylines, had_curves = _parse_path_polylines(node.attrib.get("d", ""))
            if had_curves:
                warnings.append(f"Path '{node.attrib.get('id', '')}' contains curve segments simplified to straight lines.")
            for poly in polylines:
                mapped = [[round(px, 4), round(py, 4)] for px, py in (_apply_matrix(ctm, x, y) for x, y in poly)]
                kind = "line" if len(mapped) == 2 else "polyline"
                model.add_item(
                    kind,
                    points=mapped,
                    stroke_width=stroke_width,
                    stroke_color=raw_stroke,
                    line_style=line_style,
                    stroke_dasharray=dasharray_str if line_style == "custom" else "",
                )
            return

        if tag == "text":
            x_raw = _text_attr(node, "x", eff_style, "0")
            y_raw = _text_attr(node, "y", eff_style, "0")
            tx, ty = _apply_matrix(ctm, _parse_float(x_raw, 0.0), _parse_float(y_raw, 0.0))
            content = _extract_text_content(node)
            editable = _editable_attr(node)
            autofill = _autofill_attr(node)
            field_id = get_or_create_field(editable, autofill=autofill) if editable else None

            font_family = (_text_attr(node, "font-family", eff_style, "DejaVu Sans") or "DejaVu Sans").strip("'\"")
            font_weight = (_text_attr(node, "font-weight", eff_style, "normal") or "normal").lower()
            font_style = (_text_attr(node, "font-style", eff_style, "normal") or "normal").lower()
            if font_style not in ("normal", "italic", "oblique"):
                font_style = "normal"
            elif font_style == "oblique":
                font_style = "italic"
            font_size_raw = _text_attr(node, "font-size", eff_style, None)
            _, sy = _matrix_scale(ctm)
            if font_size_raw:
                font_size = _parse_length_mm(font_size_raw, default=3.5, unit_scale_mm=sy)
            else:
                font_size = 3.5

            text_color = _text_attr(node, "fill", eff_style, "#000000") or "#000000"
            if text_color.lower() == "none":
                text_color = "#000000"

            anchor = (_text_attr(node, "text-anchor", eff_style, "start") or "start").lower()
            alignment = {"middle": "center", "end": "right"}.get(anchor, "left")
            rotation = _matrix_rotation_deg(ctm)

            model.add_item(
                "text",
                x=round(tx, 4),
                y=round(ty, 4),
                text=content,
                field_id=field_id,
                font_family=font_family,
                font_size=round(max(font_size, 0.5), 3),
                font_weight="bold" if font_weight in ("bold", "700", "800", "900") else "normal",
                font_style=font_style,
                alignment=alignment,
                rotation=rotation,
                stroke_color=text_color,
            )
            return

        warnings.append(f"Unsupported SVG element <{tag}> skipped.")

    walk(root, root_matrix, {})
    return ImportResult(model=model, warnings=warnings, source_kind="svg")


def sidecar_json_path(svg_path: str) -> str:
    return os.path.splitext(svg_path)[0] + ".sheettemplate.json"


def load_svg(path: str) -> ImportResult:
    with open(path, "r", encoding="utf-8") as stream:
        svg_text = stream.read()
    name = os.path.splitext(os.path.basename(path))[0]
    return from_svg(svg_text, name=name)


def load_template_for_path(svg_path: str) -> ImportResult:
    """Load a template from its SheetTemplatizor JSON sidecar if present, else parse the SVG."""
    json_path = sidecar_json_path(svg_path)
    if os.path.isfile(json_path):
        model = TemplateModel.load_json(json_path)
        return ImportResult(model=model, warnings=[], source_kind="json")
    return load_svg(svg_path)

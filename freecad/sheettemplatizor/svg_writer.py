# SPDX-License-Identifier: MIT
"""TechDraw-compatible SVG writer for the supported model subset."""

from __future__ import annotations

# Only builds XML output; nothing is parsed here.
from xml.etree.ElementTree import Element, SubElement, tostring  # nosec B405

from .model import dash_pattern_mm

SVG_NS = "http://www.w3.org/2000/svg"
FREECAD_NS = "https://www.freecad.org/wiki/index.php?title=Svg_Namespace"


def _fmt_num(value: float) -> str:
    return f"{float(value):.4f}".rstrip("0").rstrip(".") or "0"


def _apply_stroke_attrs(attrs: dict, item) -> None:
    stroke = getattr(item, "stroke_color", "#000000") or "#000000"
    stroke_w = max(float(getattr(item, "stroke_width", 0.25) or 0.25), 0.01)
    attrs["stroke"] = stroke
    attrs["stroke-width"] = _fmt_num(stroke_w)
    line_style = getattr(item, "line_style", "solid") or "solid"
    custom_dash = getattr(item, "stroke_dasharray", "") or ""
    pattern = dash_pattern_mm(line_style, stroke_w, custom_dash)
    if pattern:
        attrs["stroke-dasharray"] = ",".join(_fmt_num(v) for v in pattern)


def to_svg(model) -> str:
    has_fields = any(
        item.kind == "text" and item.field_id and model.field_by_id(item.field_id)
        for item in model.items
    )
    root_attrs = {
        "xmlns": SVG_NS,
        "version": "1.1",
        "width": f"{_fmt_num(model.width)}mm",
        "height": f"{_fmt_num(model.height)}mm",
        "viewBox": f"0 0 {_fmt_num(model.width)} {_fmt_num(model.height)}",
    }
    if has_fields:
        root_attrs["xmlns:freecad"] = FREECAD_NS
    root = Element("svg", root_attrs)
    for item in model.items:
        if item.kind == "line" and len(item.points) >= 2:
            attrs = {
                "x1": _fmt_num(item.points[0][0]),
                "y1": _fmt_num(item.points[0][1]),
                "x2": _fmt_num(item.points[1][0]),
                "y2": _fmt_num(item.points[1][1]),
            }
            _apply_stroke_attrs(attrs, item)
            SubElement(root, "line", attrs)
        elif item.kind == "polyline" and item.points:
            attrs = {
                "points": " ".join(f"{_fmt_num(x)},{_fmt_num(y)}" for x, y in item.points),
                "fill": "none",
            }
            _apply_stroke_attrs(attrs, item)
            SubElement(root, "polyline", attrs)
        elif item.kind == "rectangle":
            fill_color = getattr(item, "fill_color", "none") or "none"
            attrs = {
                "x": _fmt_num(item.x),
                "y": _fmt_num(item.y),
                "width": _fmt_num(item.width),
                "height": _fmt_num(item.height),
                "fill": fill_color,
            }
            _apply_stroke_attrs(attrs, item)
            SubElement(root, "rect", attrs)
        elif item.kind == "circle":
            fill_color = getattr(item, "fill_color", "none") or "none"
            attrs = {
                "cx": _fmt_num(item.x),
                "cy": _fmt_num(item.y),
                "r": _fmt_num(item.radius),
                "fill": fill_color,
            }
            _apply_stroke_attrs(attrs, item)
            SubElement(root, "circle", attrs)
        elif item.kind == "text":
            fill = getattr(item, "stroke_color", "#000000") or "#000000"
            font_family = getattr(item, "font_family", "DejaVu Sans") or "DejaVu Sans"
            font_size = max(float(getattr(item, "font_size", 3.5) or 3.5), 0.1)
            font_weight = getattr(item, "font_weight", "normal") or "normal"
            font_style = getattr(item, "font_style", "normal") or "normal"
            alignment = getattr(item, "alignment", "left") or "left"
            anchor = {"center": "middle", "right": "end"}.get(alignment, "start")

            # Use unitless user units for font-size (1 user unit = 1 mm via viewBox)
            # so Qt's QSvgRenderer in FreeCAD TechDraw renders at exact mm height.
            attributes = {
                "x": _fmt_num(item.x),
                "y": _fmt_num(item.y),
                "fill": fill,
                "font-family": font_family,
                "font-size": _fmt_num(font_size),
                "font-weight": font_weight,
            }
            if font_style != "normal":
                attributes["font-style"] = font_style
            if anchor != "start":
                attributes["text-anchor"] = anchor
            if item.rotation:
                attributes["transform"] = f"rotate({_fmt_num(item.rotation)} {_fmt_num(item.x)} {_fmt_num(item.y)})"
            field_def = model.field_by_id(item.field_id) if item.field_id else None
            if field_def:
                attributes["freecad:editable"] = field_def.label
                if field_def.autofill:
                    attributes["freecad:autofill"] = field_def.autofill
                node = SubElement(root, "text", attributes)
                tspan = SubElement(node, "tspan", {"x": _fmt_num(item.x), "y": _fmt_num(item.y)})
                tspan.text = item.text
            else:
                node = SubElement(root, "text", attributes)
                node.text = item.text
    return '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n' + tostring(root, encoding="unicode")

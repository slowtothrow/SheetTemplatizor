# SPDX-License-Identifier: MIT
"""Serializable source model for TechDraw templates."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields as dataclass_fields
import json
from typing import Any, Dict, Iterable, List, Optional, Tuple
from uuid import uuid4


import re

LINE_STYLES = ("solid", "dashed", "dotted", "dash-dot", "dash-dot-dot", "custom")
AUTOFILL_KEYS = ("", "author", "date", "organization", "scale", "sheet", "title")

_DASH_NUM_RE = re.compile(r"(?:\d+\.?\d*|\.\d+)")


def parse_dasharray_mm(raw: str) -> List[float]:
    """Parse an SVG stroke-dasharray string into a list of positive mm lengths."""
    if not raw or raw.strip().lower() == "none":
        return []
    values = [float(n) for n in _DASH_NUM_RE.findall(raw)]
    return [v for v in values if v > 0.0]


def dash_pattern_mm(line_style: str, stroke_width: float = 0.25, custom_dasharray: str = "") -> List[float]:
    """Return SVG dash lengths in mm for a line style preset or custom dasharray."""
    style = (line_style or "solid").strip().lower()
    if style == "solid":
        return []
    if style == "custom":
        return parse_dasharray_mm(custom_dasharray)
    sw = max(float(stroke_width or 0.25), 0.1)
    if style == "dashed":
        return [round(max(sw * 8.0, 2.0), 3), round(max(sw * 4.0, 1.0), 3)]
    if style == "dotted":
        return [round(max(sw * 1.5, 0.35), 3), round(max(sw * 3.0, 0.75), 3)]
    if style == "dash-dot":
        dash = round(max(sw * 10.0, 3.0), 3)
        gap = round(max(sw * 3.0, 0.8), 3)
        dot = round(max(sw * 2.0, 0.5), 3)
        return [dash, gap, dot, gap]
    if style == "dash-dot-dot":
        dash = round(max(sw * 10.0, 3.0), 3)
        gap = round(max(sw * 3.0, 0.8), 3)
        dot = round(max(sw * 2.0, 0.5), 3)
        return [dash, gap, dot, gap, dot, gap]
    return parse_dasharray_mm(custom_dasharray)


def classify_dasharray(pattern_mm: List[float]) -> str:
    """Classify an imported mm dash pattern into a named style or 'custom'."""
    if not pattern_mm:
        return "solid"
    if len(pattern_mm) == 2:
        dash, gap = pattern_mm
        if dash <= gap * 0.75 and dash <= 1.0:
            return "dotted"
        return "dashed"
    if len(pattern_mm) == 4:
        return "dash-dot"
    if len(pattern_mm) == 6:
        return "dash-dot-dot"
    return "custom"


def new_id() -> str:
    return uuid4().hex


@dataclass
class FieldDefinition:
    id: str
    label: str
    autofill: str = ""


@dataclass
class TemplateItem:
    id: str
    kind: str
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    points: List[List[float]] = field(default_factory=list)
    radius: float = 0.0
    text: str = ""
    field_id: Optional[str] = None
    font_family: str = "DejaVu Sans"
    font_size: float = 3.5
    font_weight: str = "normal"
    font_style: str = "normal"
    alignment: str = "left"
    rotation: float = 0.0
    stroke_width: float = 0.25
    stroke_color: str = "#000000"
    line_style: str = "solid"
    stroke_dasharray: str = ""
    fill_color: str = "none"


_ITEM_KEYS = {f.name for f in dataclass_fields(TemplateItem)}
_FIELD_KEYS = {f.name for f in dataclass_fields(FieldDefinition)}


@dataclass
class TemplateModel:
    name: str = "Untitled template"
    family: str = "Default"
    width: float = 297.0
    height: float = 210.0
    orientation: str = "landscape"
    items: List[TemplateItem] = field(default_factory=list)
    fields: List[FieldDefinition] = field(default_factory=list)

    def add_item(self, kind: str, **values: Any) -> TemplateItem:
        item = TemplateItem(id=new_id(), kind=kind, **values)
        self.items.append(item)
        return item

    def item_by_id(self, item_id: str) -> Optional[TemplateItem]:
        return next((item for item in self.items if item.id == item_id), None)

    def remove_items(self, item_ids: Iterable[str]) -> int:
        id_set = set(item_ids)
        before = len(self.items)
        self.items = [item for item in self.items if item.id not in id_set]
        self._prune_unused_fields()
        return before - len(self.items)

    def duplicate_items(
        self, item_ids: Iterable[str], offset_mm: Tuple[float, float] = (5.0, 5.0)
    ) -> List[TemplateItem]:
        id_set = set(item_ids)
        dx, dy = offset_mm
        created: List[TemplateItem] = []
        for item in list(self.items):
            if item.id not in id_set:
                continue
            data = asdict(item)
            data["id"] = new_id()
            data["points"] = [[pt[0] + dx, pt[1] + dy] for pt in data.get("points", [])]
            if item.kind not in ("line", "polyline"):
                data["x"] = data["x"] + dx
                data["y"] = data["y"] + dy
            # If the original text was bound to a field, create a distinct field name so it doesn't collide.
            if item.field_id:
                orig_field = self.field_by_id(item.field_id)
                if orig_field:
                    new_field = self.add_field(label=f"{orig_field.label}_copy", autofill=orig_field.autofill)
                    data["field_id"] = new_field.id
            clone = TemplateItem(**data)
            self.items.append(clone)
            created.append(clone)
        return created

    @staticmethod
    def translate_item(item: TemplateItem, dx: float, dy: float) -> None:
        if item.kind in ("line", "polyline") and item.points:
            item.points = [[round(pt[0] + dx, 4), round(pt[1] + dy, 4)] for pt in item.points]
        else:
            item.x = round(item.x + dx, 4)
            item.y = round(item.y + dy, 4)

    def add_field(self, label: str, autofill: str = "") -> FieldDefinition:
        definition = FieldDefinition(id=new_id(), label=label, autofill=autofill)
        self.fields.append(definition)
        return definition

    def field_by_id(self, field_id: str) -> Optional[FieldDefinition]:
        return next((item for item in self.fields if item.id == field_id), None)

    def field_by_label(self, label: str) -> Optional[FieldDefinition]:
        return next((item for item in self.fields if item.label == label), None)

    def field_label_for_item(self, item: TemplateItem) -> str:
        if not item.field_id:
            return ""
        definition = self.field_by_id(item.field_id)
        return definition.label if definition else ""

    def field_autofill_for_item(self, item: TemplateItem) -> str:
        if not item.field_id:
            return ""
        definition = self.field_by_id(item.field_id)
        return definition.autofill if definition else ""

    def set_item_field_autofill(self, item: TemplateItem, autofill: str) -> None:
        if not item.field_id:
            return
        definition = self.field_by_id(item.field_id)
        if definition is not None:
            definition.autofill = autofill.strip()

    def set_item_field_label(self, item: TemplateItem, label: str) -> None:
        cleaned = label.strip()
        if not cleaned:
            item.field_id = None
            self._prune_unused_fields()
            return
        if item.field_id:
            existing = self.field_by_id(item.field_id)
            if existing is not None:
                # Rename if only this item uses it, otherwise bind/create target label.
                shared = any(other.id != item.id and other.field_id == existing.id for other in self.items)
                if not shared:
                    existing.label = cleaned
                    return
        target = self.field_by_label(cleaned)
        if target is None:
            target = self.add_field(label=cleaned)
        item.field_id = target.id
        self._prune_unused_fields()

    def _prune_unused_fields(self) -> None:
        used_ids = {item.field_id for item in self.items if item.field_id}
        self.fields = [f for f in self.fields if f.id in used_ids]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def snapshot(self) -> Dict[str, Any]:
        return json.loads(json.dumps(self.to_dict()))

    def restore(self, data: Dict[str, Any]) -> None:
        restored = TemplateModel.from_dict(data)
        self.name = restored.name
        self.family = restored.family
        self.width = restored.width
        self.height = restored.height
        self.orientation = restored.orientation
        self.items = restored.items
        self.fields = restored.fields

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TemplateModel":
        fields = [
            FieldDefinition(**{k: v for k, v in item.items() if k in _FIELD_KEYS})
            for item in data.get("fields", [])
        ]
        items = [
            TemplateItem(**{k: v for k, v in item.items() if k in _ITEM_KEYS})
            for item in data.get("items", [])
        ]
        values = {
            key: value
            for key, value in data.items()
            if key in {"name", "family", "width", "height", "orientation"}
        }
        return cls(fields=fields, items=items, **values)

    def save_json(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(self.to_dict(), stream, indent=2)

    @classmethod
    def load_json(cls, path: str) -> "TemplateModel":
        with open(path, "r", encoding="utf-8") as stream:
            return cls.from_dict(json.load(stream))

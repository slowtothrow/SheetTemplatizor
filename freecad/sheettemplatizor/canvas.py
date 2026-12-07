# SPDX-License-Identifier: MIT
"""Interactive pan/zoom/select/drag/resize Qt canvas for SheetTemplatizor."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide import QtCore, QtGui, QtWidgets

from .model import TemplateItem, TemplateModel, dash_pattern_mm


_MIN_ZOOM = 0.08
_MAX_ZOOM = 40.0
_ZOOM_STEP = 1.18


def _qcolor(color_str: str, fallback: str = "#000000") -> QtGui.QColor:
    color = QtGui.QColor(color_str or fallback)
    if not color.isValid():
        color = QtGui.QColor(fallback)
    return color


def _build_item_path(item: TemplateItem) -> QtGui.QPainterPath:
    path = QtGui.QPainterPath()
    if item.kind == "rectangle":
        path.addRect(QtCore.QRectF(item.x, item.y, max(item.width, 0.0), max(item.height, 0.0)))
    elif item.kind == "circle":
        r = max(item.radius, 0.0)
        path.addEllipse(QtCore.QPointF(item.x, item.y), r, r)
    elif item.kind == "line" and len(item.points) >= 2:
        path.moveTo(item.points[0][0], item.points[0][1])
        path.lineTo(item.points[1][0], item.points[1][1])
    elif item.kind == "polyline" and len(item.points) >= 2:
        path.moveTo(item.points[0][0], item.points[0][1])
        for pt in item.points[1:]:
            path.lineTo(pt[0], pt[1])
    return path


class _ResizeHandle(QtWidgets.QGraphicsRectItem):
    """Screen-constant draggable handle for resizing shapes or moving endpoints."""

    def __init__(self, canvas: "TemplateCanvas", item_id: str, handle_key: str, x: float, y: float):
        super().__init__(-4.5, -4.5, 9.0, 9.0)
        self.canvas = canvas
        self.item_id = item_id
        self.handle_key = handle_key
        self._dragging = False
        self.setPos(x, y)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
        self.setZValue(1000.0)
        self.setCursor(QtCore.Qt.CrossCursor)
        self.setPen(QtGui.QPen(QtGui.QColor("#0d47a1"), 1.2))
        self.setBrush(QtGui.QBrush(QtGui.QColor("#ffffff")))
        self.setAcceptedMouseButtons(QtCore.Qt.LeftButton)

    def mousePressEvent(self, event) -> None:
        if event.button() == QtCore.Qt.LeftButton:
            self._dragging = True
            self.canvas._begin_handle_drag(self.item_id, self.handle_key)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            pt = self.canvas._snap_point(event.scenePos())
            self.setPos(pt)
            self.canvas._update_handle_drag(self.item_id, self.handle_key, pt.x(), pt.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == QtCore.Qt.LeftButton:
            self._dragging = False
            pt = self.canvas._snap_point(event.scenePos())
            self.setPos(pt)
            self.canvas._finish_handle_drag(self.item_id, self.handle_key, pt.x(), pt.y())
            event.accept()
            return
        super().mouseReleaseEvent(event)


class TemplateShapeGraphicsItem(QtWidgets.QGraphicsPathItem):
    """Interactive selectable/movable graphic for line, polyline, rectangle, or circle."""

    def __init__(self, canvas: "TemplateCanvas", item: TemplateItem):
        super().__init__()
        self.canvas = canvas
        self.item_id = item.id
        self.item_kind = item.kind
        self._stroke_color = _qcolor(item.stroke_color)
        self._stroke_width = max(float(item.stroke_width or 0.25), 0.05)
        self._line_style = getattr(item, "line_style", "solid") or "solid"
        self._stroke_dasharray = getattr(item, "stroke_dasharray", "") or ""
        self._dash_pattern_mm = dash_pattern_mm(self._line_style, self._stroke_width, self._stroke_dasharray)
        raw_fill = (getattr(item, "fill_color", "none") or "none").strip()
        self._fill_color = None if raw_fill.lower() in ("", "none", "transparent") else _qcolor(raw_fill)
        self._hovered = False

        self.setPath(_build_item_path(item))
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QtWidgets.QGraphicsItem.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(True)
        self.setZValue(10.0)

    def shape(self) -> QtGui.QPainterPath:
        stroker = QtGui.QPainterPathStroker()
        # Keep click tolerance generous in screen space regardless of zoom.
        view_scale = max(self.canvas.current_zoom(), 0.1)
        hit_mm = max(self._stroke_width + 1.0, 7.0 / view_scale)
        stroker.setWidth(hit_mm)
        return stroker.createStroke(self.path())

    def hoverEnterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.ItemPositionChange and self.canvas.snap_enabled:
            step = self.canvas.grid_step_mm
            if step > 0:
                return QtCore.QPointF(round(value.x() / step) * step, round(value.y() / step) * step)
        return super().itemChange(change, value)

    def _apply_dash_pattern(self, pen: QtGui.QPen, width_mm: float, cosmetic: bool) -> None:
        if not self._dash_pattern_mm:
            pen.setStyle(QtCore.Qt.SolidLine)
            return
        if cosmetic:
            # Scale mm dash lengths into pen-width multiples at current screen zoom.
            zoom = max(self.canvas.current_zoom(), 0.1)
            px_w = max(pen.widthF(), 1.0)
            pattern = [max((d * zoom) / px_w, 0.5) for d in self._dash_pattern_mm]
        else:
            denom = max(width_mm, 0.05)
            pattern = [max(d / denom, 0.2) for d in self._dash_pattern_mm]
        if len(pattern) % 2 == 1:
            pattern = pattern * 2
        pen.setDashPattern(pattern)

    def paint(self, painter: QtGui.QPainter, option, widget=None) -> None:
        is_selected = self.isSelected()
        if is_selected:
            pen = QtGui.QPen(QtGui.QColor("#1a73e8"), max(self._stroke_width, 0.6))
            pen.setCosmetic(True)
            pen.setWidthF(2.2)
            self._apply_dash_pattern(pen, self._stroke_width, cosmetic=True)
        elif self._hovered:
            pen = QtGui.QPen(QtGui.QColor("#4285f4"), max(self._stroke_width, 0.5))
            pen.setCosmetic(True)
            pen.setWidthF(1.8)
            self._apply_dash_pattern(pen, self._stroke_width, cosmetic=True)
        else:
            pen = QtGui.QPen(self._stroke_color, self._stroke_width)
            self._apply_dash_pattern(pen, self._stroke_width, cosmetic=False)
        painter.setPen(pen)
        if self._fill_color is not None and self.item_kind in ("rectangle", "circle"):
            painter.setBrush(QtGui.QBrush(self._fill_color))
        else:
            painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawPath(self.path())


class TemplateTextGraphicsItem(QtWidgets.QGraphicsItem):
    """Interactive selectable/movable text item rendered cleanly in mm coordinates."""

    _TEXT_SCALE = 10.0  # Render QFont at 10x and scale down 0.1x for crisp vector text at any zoom.

    def __init__(self, canvas: "TemplateCanvas", item: TemplateItem, field_label: str = ""):
        super().__init__()
        self.canvas = canvas
        self.item_id = item.id
        self.item_kind = "text"
        self.text_value = item.text or ""
        self.field_label = field_label
        self.font_family = item.font_family or "DejaVu Sans"
        self.font_size = max(float(item.font_size or 3.5), 0.5)
        self.font_weight = item.font_weight or "normal"
        self.font_style = getattr(item, "font_style", "normal") or "normal"
        self.alignment = item.alignment or "left"
        self.text_color = _qcolor(item.stroke_color)
        self._hovered = False

        self.setPos(item.x, item.y)
        self.setRotation(item.rotation or 0.0)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QtWidgets.QGraphicsItem.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(True)
        self.setZValue(20.0)

        self._font = self._make_font()
        self._rect = self._compute_rect()

    def _make_font(self) -> QtGui.QFont:
        font = QtGui.QFont(self.font_family)
        font.setPixelSize(max(int(round(self.font_size * self._TEXT_SCALE)), 6))
        if str(self.font_weight).lower() == "bold":
            font.setBold(True)
        if str(self.font_style).lower() in ("italic", "oblique"):
            font.setItalic(True)
        return font

    def _compute_rect(self) -> QtCore.QRectF:
        metrics = QtGui.QFontMetricsF(self._font)
        display = self.text_value or (f"[{self.field_label}]" if self.field_label else "(text)")
        w_mm = max(metrics.horizontalAdvance(display) / self._TEXT_SCALE, 4.0)
        ascent_mm = metrics.ascent() / self._TEXT_SCALE
        descent_mm = metrics.descent() / self._TEXT_SCALE
        h_mm = max(ascent_mm + descent_mm, self.font_size)
        if self.alignment == "center":
            x0 = -w_mm / 2.0
        elif self.alignment == "right":
            x0 = -w_mm
        else:
            x0 = 0.0
        return QtCore.QRectF(x0, -ascent_mm, w_mm, h_mm).adjusted(-0.5, -0.5, 0.5, 0.5)

    def boundingRect(self) -> QtCore.QRectF:
        return self._rect

    def hoverEnterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.canvas.itemActivated.emit(self.item_id)
        event.accept()

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.ItemPositionChange and self.canvas.snap_enabled:
            step = self.canvas.grid_step_mm
            if step > 0:
                return QtCore.QPointF(round(value.x() / step) * step, round(value.y() / step) * step)
        return super().itemChange(change, value)

    def paint(self, painter: QtGui.QPainter, option, widget=None) -> None:
        painter.save()
        if self.field_label:
            # Subtle TechDraw-style green box indicating an editable template field.
            field_pen = QtGui.QPen(QtGui.QColor("#2e7d32"))
            field_pen.setCosmetic(True)
            field_pen.setStyle(QtCore.Qt.DashLine)
            field_pen.setWidthF(1.0)
            painter.setPen(field_pen)
            painter.setBrush(QtGui.QColor(46, 125, 50, 22))
            painter.drawRect(self._rect)

        if self.isSelected() or self._hovered:
            sel_pen = QtGui.QPen(QtGui.QColor("#1a73e8" if self.isSelected() else "#64b5f6"))
            sel_pen.setCosmetic(True)
            sel_pen.setWidthF(1.8 if self.isSelected() else 1.2)
            painter.setPen(sel_pen)
            painter.setBrush(QtGui.QColor(26, 115, 232, 28) if self.isSelected() else QtCore.Qt.NoBrush)
            painter.drawRect(self._rect)

        painter.scale(1.0 / self._TEXT_SCALE, 1.0 / self._TEXT_SCALE)
        painter.setFont(self._font)
        painter.setPen(QtGui.QPen(QtGui.QColor("#1a73e8") if self.isSelected() else self.text_color))
        display = self.text_value or (f"[{self.field_label}]" if self.field_label else "(text)")
        metrics = QtGui.QFontMetricsF(self._font)
        w_px = metrics.horizontalAdvance(display)
        if self.alignment == "center":
            x_px = -w_px / 2.0
        elif self.alignment == "right":
            x_px = -w_px
        else:
            x_px = 0.0
        painter.drawText(QtCore.QPointF(x_px, 0.0), display)
        painter.restore()


class TemplateCanvas(QtWidgets.QGraphicsView):
    """Interactive pan/zoom/select/move/resize view for a TemplateModel."""

    selectionChangedIds = QtCore.Signal(list)
    itemsMoved = QtCore.Signal(list)  # list of (item_id, dx_mm, dy_mm)
    itemGeometryEdited = QtCore.Signal(str, dict)  # item_id, updated fields dict
    itemActivated = QtCore.Signal(str)
    cursorMovedMm = QtCore.Signal(float, float)
    zoomChanged = QtCore.Signal(float)
    nudgeRequested = QtCore.Signal(float, float)
    deleteRequested = QtCore.Signal()

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__(parent)
        self._scene = QtWidgets.QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QtGui.QPainter.Antialiasing, True)
        self.setRenderHint(QtGui.QPainter.TextAntialiasing, True)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QtWidgets.QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.FullViewportUpdate)
        self.setDragMode(QtWidgets.QGraphicsView.RubberBandDrag)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setBackgroundBrush(QtGui.QBrush(QtGui.QColor("#363b42")))

        self._model: Optional[TemplateModel] = None
        self._graphics_by_id: Dict[str, QtWidgets.QGraphicsItem] = {}
        self._handles: List[_ResizeHandle] = []
        self._syncing_selection = False
        self._tool_mode = "select"
        self._panning = False
        self._pan_start = QtCore.QPoint()
        self._space_pan = False
        self._drag_start_positions: Dict[str, QtCore.QPointF] = {}
        self._handle_drag_origin: Optional[Dict[str, Any]] = None

        self.show_grid = True
        self.snap_enabled = False
        self.grid_step_mm = 5.0
        self.nudge_step_mm = 1.0
        self.fine_nudge_step_mm = 0.1

        self._scene.selectionChanged.connect(self._on_scene_selection_changed)

    def current_zoom(self) -> float:
        return self.transform().m11()

    def set_tool_mode(self, mode: str) -> None:
        self._tool_mode = "pan" if mode == "pan" else "select"
        if self._tool_mode == "pan":
            self.setDragMode(QtWidgets.QGraphicsView.NoDrag)
            self.viewport().setCursor(QtCore.Qt.OpenHandCursor)
        else:
            self.setDragMode(QtWidgets.QGraphicsView.RubberBandDrag)
            self.viewport().unsetCursor()

    def set_grid_options(self, show_grid: bool, snap_enabled: bool, grid_step_mm: float) -> None:
        self.show_grid = bool(show_grid)
        self.snap_enabled = bool(snap_enabled)
        self.grid_step_mm = max(float(grid_step_mm), 0.1)
        self.viewport().update()

    def set_nudge_steps(self, normal_step_mm: float, fine_step_mm: float) -> None:
        self.nudge_step_mm = max(float(normal_step_mm), 0.05)
        self.fine_nudge_step_mm = max(float(fine_step_mm), 0.01)

    def _snap_point(self, pt: QtCore.QPointF) -> QtCore.QPointF:
        if not self.snap_enabled or self.grid_step_mm <= 0:
            return pt
        s = self.grid_step_mm
        return QtCore.QPointF(round(pt.x() / s) * s, round(pt.y() / s) * s)

    def rebuild(self, model: TemplateModel, preserve_selection: Optional[Sequence[str]] = None) -> None:
        self._model = model
        selected_ids = (
            list(preserve_selection)
            if preserve_selection is not None
            else self.selected_item_ids()
        )
        self._syncing_selection = True
        try:
            self._clear_handles()
            self._scene.clear()
            self._graphics_by_id.clear()

            margin = max(model.width, model.height) * 0.25
            self._scene.setSceneRect(-margin, -margin, model.width + 2 * margin, model.height + 2 * margin)

            for item in model.items:
                if item.kind == "text":
                    label = model.field_label_for_item(item)
                    gfx = TemplateTextGraphicsItem(self, item, field_label=label)
                else:
                    gfx = TemplateShapeGraphicsItem(self, item)
                self._scene.addItem(gfx)
                self._graphics_by_id[item.id] = gfx

            selected_set = set(selected_ids)
            for item_id, gfx in self._graphics_by_id.items():
                if item_id in selected_set:
                    gfx.setSelected(True)
        finally:
            self._syncing_selection = False

        self._rebuild_handles()
        self.viewport().update()

    def selected_item_ids(self) -> List[str]:
        result: List[str] = []
        for gfx in self._scene.selectedItems():
            item_id = getattr(gfx, "item_id", None)
            if item_id:
                result.append(item_id)
        return result

    def select_item_ids(self, item_ids: Sequence[str], ensure_visible: bool = False) -> None:
        id_set = set(item_ids)
        self._syncing_selection = True
        try:
            for item_id, gfx in self._graphics_by_id.items():
                gfx.setSelected(item_id in id_set)
        finally:
            self._syncing_selection = False
        self._rebuild_handles()
        if ensure_visible and item_ids:
            first = self._graphics_by_id.get(item_ids[0])
            if first is not None:
                self.ensureVisible(first, 40, 40)

    def zoom_in(self) -> None:
        self._apply_zoom(_ZOOM_STEP)

    def zoom_out(self) -> None:
        self._apply_zoom(1.0 / _ZOOM_STEP)

    def _apply_zoom(self, factor: float) -> None:
        current = self.current_zoom()
        target = max(_MIN_ZOOM, min(_MAX_ZOOM, current * factor))
        if current > 0:
            actual = target / current
            self.scale(actual, actual)
            self.zoomChanged.emit(self.current_zoom())

    def fit_page(self) -> None:
        if self._model is None:
            return
        pad = max(self._model.width, self._model.height) * 0.04
        rect = QtCore.QRectF(-pad, -pad, self._model.width + 2 * pad, self._model.height + 2 * pad)
        self.fitInView(rect, QtCore.Qt.KeepAspectRatio)
        self.zoomChanged.emit(self.current_zoom())

    def zoom_to_selection(self) -> None:
        selected = [g for g in self._scene.selectedItems() if hasattr(g, "item_id")]
        if not selected:
            self.fit_page()
            return
        union = QtCore.QRectF()
        for gfx in selected:
            union = union.united(gfx.sceneBoundingRect())
        if union.isEmpty():
            return
        pad = max(union.width(), union.height(), 15.0) * 0.25
        self.fitInView(union.adjusted(-pad, -pad, pad, pad), QtCore.Qt.KeepAspectRatio)
        self.zoomChanged.emit(self.current_zoom())

    def drawBackground(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        super().drawBackground(painter, rect)
        if self._model is None:
            return
        page_rect = QtCore.QRectF(0.0, 0.0, self._model.width, self._model.height)

        # Page shadow
        shadow_offset = max(2.0 / max(self.current_zoom(), 0.1), 1.5)
        painter.save()
        painter.fillRect(page_rect.translated(shadow_offset, shadow_offset), QtGui.QColor(0, 0, 0, 80))
        painter.fillRect(page_rect, QtGui.QColor("#ffffff"))

        # Optional grid inside page boundary
        if self.show_grid and self.grid_step_mm > 0:
            step = self.grid_step_mm
            # Coarsen displayed grid automatically when zoomed way out so lines never turn solid.
            while step * self.current_zoom() < 8.0:
                step *= 2.0
            grid_pen = QtGui.QPen(QtGui.QColor("#e4e7ec"))
            grid_pen.setCosmetic(True)
            grid_pen.setWidthF(1.0)
            painter.setPen(grid_pen)
            vis = rect.intersected(page_rect)
            if not vis.isEmpty():
                x = math.floor(vis.left() / step) * step
                while x <= vis.right():
                    if 0.0 < x < self._model.width:
                        painter.drawLine(QtCore.QPointF(x, vis.top()), QtCore.QPointF(x, vis.bottom()))
                    x += step
                y = math.floor(vis.top() / step) * step
                while y <= vis.bottom():
                    if 0.0 < y < self._model.height:
                        painter.drawLine(QtCore.QPointF(vis.left(), y), QtCore.QPointF(vis.right(), y))
                    y += step

        border_pen = QtGui.QPen(QtGui.QColor("#22262b"))
        border_pen.setCosmetic(True)
        border_pen.setWidthF(1.5)
        painter.setPen(border_pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawRect(page_rect)
        painter.restore()

    def _on_scene_selection_changed(self) -> None:
        if self._syncing_selection:
            return
        self._rebuild_handles()
        self.selectionChangedIds.emit(self.selected_item_ids())

    def _clear_handles(self) -> None:
        for handle in self._handles:
            if handle.scene() is self._scene:
                self._scene.removeItem(handle)
        self._handles.clear()

    def _rebuild_handles(self) -> None:
        self._clear_handles()
        if self._model is None:
            return
        sel_ids = self.selected_item_ids()
        if len(sel_ids) != 1:
            return
        item = self._model.item_by_id(sel_ids[0])
        if item is None:
            return
        coords: List[Tuple[str, float, float]] = []
        if item.kind == "rectangle":
            coords = [
                ("tl", item.x, item.y),
                ("tr", item.x + item.width, item.y),
                ("bl", item.x, item.y + item.height),
                ("br", item.x + item.width, item.y + item.height),
            ]
        elif item.kind == "line" and len(item.points) >= 2:
            coords = [
                ("p0", item.points[0][0], item.points[0][1]),
                ("p1", item.points[1][0], item.points[1][1]),
            ]
        elif item.kind == "circle":
            coords = [("radius", item.x + item.radius, item.y)]
        elif item.kind == "polyline" and 2 <= len(item.points) <= 24:
            coords = [(f"v{i}", pt[0], pt[1]) for i, pt in enumerate(item.points)]

        for key, hx, hy in coords:
            handle = _ResizeHandle(self, item.id, key, hx, hy)
            self._scene.addItem(handle)
            self._handles.append(handle)

    def _begin_handle_drag(self, item_id: str, handle_key: str) -> None:
        if self._model is None:
            return
        item = self._model.item_by_id(item_id)
        if item is None:
            return
        self._handle_drag_origin = {
            "kind": item.kind,
            "x": item.x,
            "y": item.y,
            "width": item.width,
            "height": item.height,
            "radius": item.radius,
            "points": [list(pt) for pt in item.points],
        }

    def _compute_handle_props(self, handle_key: str, x: float, y: float) -> Dict[str, Any]:
        orig = self._handle_drag_origin
        if not orig:
            return {}
        kind = orig["kind"]
        if kind == "rectangle":
            x0, y0 = orig["x"], orig["y"]
            x1, y1 = x0 + orig["width"], y0 + orig["height"]
            if handle_key == "tl":
                x0, y0 = x, y
            elif handle_key == "tr":
                x1, y0 = x, y
            elif handle_key == "bl":
                x0, y1 = x, y
            elif handle_key == "br":
                x1, y1 = x, y
            nx, ny = min(x0, x1), min(y0, y1)
            return {
                "x": round(nx, 4),
                "y": round(ny, 4),
                "width": round(max(abs(x1 - x0), 0.5), 4),
                "height": round(max(abs(y1 - y0), 0.5), 4),
            }
        if kind == "line":
            pts = [list(pt) for pt in orig["points"]]
            idx = 0 if handle_key == "p0" else 1
            pts[idx] = [round(x, 4), round(y, 4)]
            return {"points": pts}
        if kind == "circle":
            r = math.hypot(x - orig["x"], y - orig["y"])
            return {"radius": round(max(r, 0.5), 4)}
        if kind == "polyline" and handle_key.startswith("v"):
            pts = [list(pt) for pt in orig["points"]]
            idx = int(handle_key[1:])
            if 0 <= idx < len(pts):
                pts[idx] = [round(x, 4), round(y, 4)]
            return {"points": pts}
        return {}

    def _update_handle_drag(self, item_id: str, handle_key: str, x: float, y: float) -> None:
        props = self._compute_handle_props(handle_key, x, y)
        gfx = self._graphics_by_id.get(item_id)
        if not props or self._model is None or not isinstance(gfx, TemplateShapeGraphicsItem):
            return
        item = self._model.item_by_id(item_id)
        if item is None:
            return
        preview = TemplateItem(
            id=item.id,
            kind=item.kind,
            x=props.get("x", item.x),
            y=props.get("y", item.y),
            width=props.get("width", item.width),
            height=props.get("height", item.height),
            radius=props.get("radius", item.radius),
            points=props.get("points", item.points),
            stroke_width=item.stroke_width,
            stroke_color=item.stroke_color,
        )
        gfx.setPath(_build_item_path(preview))

    def _finish_handle_drag(self, item_id: str, handle_key: str, x: float, y: float) -> None:
        props = self._compute_handle_props(handle_key, x, y)
        self._handle_drag_origin = None
        if props:
            self.itemGeometryEdited.emit(item_id, props)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self.zoom_in()
        elif delta < 0:
            self.zoom_out()
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == QtCore.Qt.MiddleButton or (
            event.button() == QtCore.Qt.LeftButton and (self._tool_mode == "pan" or self._space_pan)
        ):
            self._panning = True
            self._pan_start = event.pos()
            self.viewport().setCursor(QtCore.Qt.ClosedHandCursor)
            event.accept()
            return

        if event.button() == QtCore.Qt.LeftButton:
            self._drag_start_positions = {
                item_id: QtCore.QPointF(gfx.pos())
                for item_id, gfx in self._graphics_by_id.items()
            }
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        scene_pt = self.mapToScene(event.pos())
        self.cursorMovedMm.emit(scene_pt.x(), scene_pt.y())

        if self._panning:
            delta = event.pos() - self._pan_start
            self._pan_start = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._panning and event.button() in (QtCore.Qt.MiddleButton, QtCore.Qt.LeftButton):
            self._panning = False
            if self._tool_mode == "pan" or self._space_pan:
                self.viewport().setCursor(QtCore.Qt.OpenHandCursor)
            else:
                self.viewport().unsetCursor()
            event.accept()
            return

        super().mouseReleaseEvent(event)

        if event.button() == QtCore.Qt.LeftButton and self._drag_start_positions:
            moved: List[Tuple[str, float, float]] = []
            for item_id, start_pos in self._drag_start_positions.items():
                gfx = self._graphics_by_id.get(item_id)
                if gfx is None:
                    continue
                delta = gfx.pos() - start_pos
                if abs(delta.x()) > 1e-4 or abs(delta.y()) > 1e-4:
                    moved.append((item_id, round(delta.x(), 4), round(delta.y(), 4)))
            self._drag_start_positions.clear()
            if moved:
                self.itemsMoved.emit(moved)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mods = event.modifiers()
        if key == QtCore.Qt.Key_Space and not event.isAutoRepeat():
            self._space_pan = True
            self.viewport().setCursor(QtCore.Qt.OpenHandCursor)
            event.accept()
            return
        if key in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace):
            self.deleteRequested.emit()
            event.accept()
            return
        if key == QtCore.Qt.Key_F and mods == QtCore.Qt.NoModifier:
            self.fit_page()
            event.accept()
            return
        if key in (QtCore.Qt.Key_Plus, QtCore.Qt.Key_Equal):
            self.zoom_in()
            event.accept()
            return
        if key == QtCore.Qt.Key_Minus:
            self.zoom_out()
            event.accept()
            return
        if key in (QtCore.Qt.Key_Left, QtCore.Qt.Key_Right, QtCore.Qt.Key_Up, QtCore.Qt.Key_Down):
            step = self.grid_step_mm if self.snap_enabled else self.nudge_step_mm
            if mods & QtCore.Qt.ShiftModifier:
                step *= 5.0
            elif mods & QtCore.Qt.ControlModifier:
                step = self.fine_nudge_step_mm
            dx = -step if key == QtCore.Qt.Key_Left else (step if key == QtCore.Qt.Key_Right else 0.0)
            dy = -step if key == QtCore.Qt.Key_Up else (step if key == QtCore.Qt.Key_Down else 0.0)
            self.nudgeRequested.emit(dx, dy)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == QtCore.Qt.Key_Space and not event.isAutoRepeat():
            self._space_pan = False
            if self._tool_mode != "pan":
                self.viewport().unsetCursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

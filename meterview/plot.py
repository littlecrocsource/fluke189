"""The trend plot: a colored lowest-to-highest band with the average on top."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainterPath, QPen, QPolygonF

from . import theme

pg.setConfigOptions(antialias=True, background=theme.PLOT, foreground=theme.SOFT)

NOTE_REACH = 9            # pixels from a note's line where its text shows


class ValueAxis(pg.AxisItem):
    """Shows values in the unit on the meter's display, such as mV."""

    unit_scale = 1.0

    def tickStrings(self, values, scale, spacing):
        if self.logMode:
            return [f"{10 ** v / self.unit_scale:.3g}" for v in values]
        step = spacing / self.unit_scale
        digits = max(0, min(9, int(np.ceil(-np.log10(step) - 1e-9)))) if step > 0 else 0
        return [f"{v / self.unit_scale:.{digits}f}".replace("-", "−") for v in values]




class Band(pg.GraphicsObject):
    """Filled area between lowest and highest, colored by height."""

    def __init__(self):
        super().__init__()
        self.path, self.levels = QPainterPath(), (0.0, 1.0)

    def set_data(self, x, low, high, levels):
        self.prepareGeometryChange()
        self.path, self.levels = QPainterPath(), levels
        ok = ~(np.isnan(x) | np.isnan(low) | np.isnan(high))
        for part in np.split(np.arange(len(x)), np.flatnonzero(~ok)):
            part = part[ok[part]]
            if len(part) < 2:
                continue
            points = [QPointF(x[i], high[i]) for i in part] + [QPointF(x[i], low[i]) for i in part[::-1]]
            self.path.addPolygon(QPolygonF(points))
            self.path.closeSubpath()
        self.update()

    def boundingRect(self):
        return self.path.boundingRect()

    def paint(self, painter, *_):
        shade = QLinearGradient(0, self.levels[0], 0, self.levels[1])
        for stop, color in theme.HEAT:
            shade.setColorAt(stop, QColor(color))
        edge = QPen(QBrush(shade), 1)            # keeps a one-reading spike visible
        edge.setCosmetic(True)
        painter.setPen(edge)
        painter.drawPath(self.path)
        painter.setOpacity(0.6)
        painter.fillPath(self.path, QBrush(shade))


class TrendView(pg.ViewBox):
    """Scroll zooms time, drag moves it, double-click goes back to following."""

    fit = Signal()

    def mouseDoubleClickEvent(self, event):
        event.accept()
        self.fit.emit()


class TrendPlot(pg.PlotWidget):
    moved = Signal()              # the person zoomed or dragged
    cursor_moved = Signal()

    def __init__(self):
        self.view = TrendView()
        self.values = ValueAxis("left")
        super().__init__(viewBox=self.view, axisItems={"left": self.values, "bottom": pg.DateAxisItem("bottom")})
        self.setMenuEnabled(False)
        self.hideButtons()
        self.getPlotItem().layout.setContentsMargins(8, 30, 18, 8)
        self.showGrid(x=True, y=True, alpha=0.18)
        self.view.setMouseEnabled(x=True, y=False)
        self.view.sigRangeChangedManually.connect(lambda *_: self.moved.emit())
        self.view.setDefaultPadding(0)
        self.values.setWidth(74)
        self.shape, self.log = "Band", False
        self.band = Band()
        self.addItem(self.band)
        pen = lambda color, width: pg.mkPen(color, width=width)
        self.high = self.plot([], pen=pen(theme.HOT, 1.5), connect="finite")
        self.low = self.plot([], pen=pen(theme.BLUE, 1.5), connect="finite")
        self.average = self.plot([], pen=pen(theme.WHITE, 1.8), connect="finite")
        self.unit = pg.LabelItem(justify="left", color=theme.SOFT)
        self.unit.setParentItem(self.getPlotItem())
        self.unit.setPos(76, 2)
        self.gaps, self.notes = [], []
        self.pointer = None                      # where the mouse is, in scene pixels
        self.scene().sigMouseMoved.connect(self._point)
        self.cursors = []
        for name in "AB":
            line = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen(theme.CURSOR, width=1.5, style=Qt.DashLine),
                                   hoverPen=pg.mkPen(theme.WHITE, width=2),
                                   label=name, labelOpts={"position": 0.96, "color": theme.CURSOR, "movable": False})
            line.setZValue(20)
            line.hide()
            line.sigPositionChanged.connect(lambda *_: self.cursor_moved.emit())
            self.addItem(line)
            self.cursors.append(line)

    # -- drawing ---------------------------------------------------------
    def set_log(self, on: bool):
        self.log = on
        self.values.setLogMode(False, on)

    def _fit_scale(self, q):
        if not self.log:
            return q
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(q > 0, np.log10(np.where(q > 0, q, 1)), np.nan)

    def draw(self, thinned, start, end, lock_values: bool):
        x, low, avg, high = thinned
        low, avg, high = (self._fit_scale(q) for q in (low, avg, high))
        self.view.setXRange(start, end, padding=0)
        if not lock_values:
            seen = np.concatenate([low, high])
            seen = seen[np.isfinite(seen)]
            if len(seen):
                bottom, top = float(seen.min()), float(seen.max())
                room = (top - bottom) * 0.08 or max(abs(top) * 0.01, 1e-12)
                self.view.setYRange(bottom - room, top + room, padding=0)
        levels = self.view.viewRange()[1]
        lines = self.shape != "Band"
        self.band.setVisible(not lines)
        if not lines:
            self.band.set_data(x, low, high, levels)
        self.high.setVisible(lines)
        self.low.setVisible(lines)
        if lines:
            self.high.setData(x, high)
            self.low.setData(x, low)
        self.average.setData(x, avg)
        self._show_note()                        # a live plot moves under a still mouse

    def draw_gaps(self, gaps, start, end):
        """Shade each stretch without readings, and say how long the wide ones were."""
        while len(self.gaps) < len(gaps):
            region = pg.LinearRegionItem(movable=False, brush=QColor(255, 122, 89, 40), pen=pg.mkPen(None))
            label = pg.TextItem(color=theme.RED, anchor=(0.5, 1))
            region.setZValue(-5)
            self.addItem(region)
            label.setParentItem(self.getPlotItem())
            self.gaps.append((region, label))
        for i, (region, label) in enumerate(self.gaps):
            shown = bool(i < len(gaps) and gaps[i][1] > start and gaps[i][0] < end)
            region.setVisible(shown)
            wide = bool(shown and gaps[i][1] - gaps[i][0] > (end - start) * 0.012)
            label.setVisible(wide)
            if shown:
                region.setRegion(gaps[i][:2])
            if wide:
                a, b = max(gaps[i][0], start), min(gaps[i][1], end)
                spot = self.view.mapViewToScene(QPointF((a + b) / 2, self.view.viewRange()[1][1]))
                spot = self.getPlotItem().mapFromScene(spot)
                label.setText(gaps[i][2])
                half = label.boundingRect().width() / 2
                box = self.view.geometry()
                label.setPos(min(max(spot.x(), box.left() + half), box.right() - half), spot.y() + 2)

    def add_note(self, when: float, text: str):
        """Mark a moment with a thin line; its text shows only under the mouse."""
        line = pg.InfiniteLine(pos=when, angle=90, pen=pg.mkPen(theme.TEXT, width=1),
                               label=text.replace("{", "{{").replace("}", "}}"),      # pyqtgraph formats it
                               labelOpts={"position": 0.93, "color": theme.BG, "fill": theme.TEXT})
        line.addMarker("v", position=1.0, size=14)
        line.setZValue(10)
        line.label.hide()
        self.addItem(line)
        self.notes.append(line)

    def _point(self, spot):
        self.pointer = spot
        self._show_note()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._point(None)

    def _show_note(self):
        """Show the text of the note nearest the mouse, if one is within reach."""
        near = None
        if self.notes and self.pointer is not None and self.view.sceneBoundingRect().contains(self.pointer):
            when, pixel = self.view.mapSceneToView(self.pointer).x(), self.view.viewPixelSize()[0]
            near = min(self.notes, key=lambda line: abs(line.value() - when))
            if abs(near.value() - when) > NOTE_REACH * pixel:
                near = None
        for line in self.notes:
            if line.label.isVisible() != (line is near):
                line.label.setVisible(line is near)

    def clear_marks(self):
        for line in self.notes:
            self.removeItem(line)
        self.notes = []

    def set_unit(self, name: str, scale: float):
        self.unit.setText(name, size="11pt")
        if scale != self.values.unit_scale:
            self.values.unit_scale = scale
            self.values.picture = None
            self.values.update()

    def show_cursors(self, on: bool):
        (start, end), _ = self.view.viewRange()
        for line, part in zip(self.cursors, (1 / 3, 2 / 3)):
            if on and not start <= line.value() <= end:
                line.setValue(start + (end - start) * part)
            line.setVisible(on)

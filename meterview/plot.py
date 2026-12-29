"""The trend plot: a colored lowest-to-highest band with the average on top."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainterPath, QPen, QPolygonF

from . import theme
from .data import number_text

pg.setConfigOptions(antialias=True, background=theme.PLOT, foreground=theme.SOFT)

NOTE_REACH = 9            # pixels from a note's line where its text shows
LABEL_SPACE = 8           # pixels kept free between the labels above the plot


def gap_text(texts: list[str]) -> str:
    """'No reading, 3 s' and 'No reading, 9 s' share one label: 'No reading, 3 s + 9 s'."""
    kinds = list(dict.fromkeys(text.partition(", ")[0] for text in texts))
    if len(texts) > 3:
        return f"{' and '.join(kinds)}, {len(texts)} times"
    if len(kinds) > 1:
        return " + ".join(texts)
    return " + ".join([texts[0]] + [text.removeprefix(f"{kinds[0]}, ") for text in texts[1:]])


def elapsed_text(seconds: float, step: float = 1) -> str:
    """Time from the start as h:mm:ss, with a decimal when the steps are that fine."""
    digits = 0 if step >= 1 else min(3, int(np.ceil(-np.log10(step))))
    sign, rest = "−" if seconds < 0 else "", round(abs(seconds), digits)
    return f"{sign}{int(rest // 3600)}:{int(rest // 60 % 60):02d}:{rest % 60:0{digits + 3 if digits else 2}.{digits}f}"


class TimeAxis(pg.DateAxisItem):
    """Clock times, or time from the start when a file has no clock times."""

    STEPS = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400]
    elapsed = False
    minutes = False               # plain minutes, "0 10 20", while they are easy to read

    def tickValues(self, low, high, size):
        if not self.elapsed:
            return super().tickValues(low, high, size)
        least = (high - low) / max(1, size) * 90           # a label needs about 90 pixels
        step = next((s for s in self.STEPS if s >= least), self.STEPS[-1] * np.ceil(least / self.STEPS[-1]))
        return [(step, (np.arange(np.ceil(low / step), np.floor(high / step) + 1) * step).tolist())]

    def tickStrings(self, values, scale, spacing):
        if not self.elapsed:
            return super().tickStrings(values, scale, spacing)
        if self.minutes and spacing >= 60 and all(abs(v) <= 3 * 3600 for v in values):
            texts = [number_text(v / 60, 0) for v in values]
            return texts[:-1] + [f"{t} min" for t in texts[-1:]]
        return [elapsed_text(v, spacing) for v in values]


class ValueAxis(pg.AxisItem):
    """Shows values in the unit on the meter's display, such as mV."""

    unit_scale = 1.0

    def tickStrings(self, values, scale, spacing):
        if self.logMode:
            return [f"{10 ** v / self.unit_scale:.3g}" for v in values]
        step = spacing / self.unit_scale
        digits = max(0, min(9, int(np.ceil(-np.log10(step) - 1e-9)))) if step > 0 else 0
        return [number_text(v / self.unit_scale, digits) for v in values]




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


class Shade(pg.GraphicsObject):
    """Tints the flagged stretches over the whole height. Even one reading is wide enough to see."""

    LEAST = 3             # pixels

    def __init__(self, color):
        super().__init__()
        self.color, self.found = QColor(color), None
        self.color.setAlphaF(0.16)
        self.setZValue(-6)

    def show_flags(self, found):
        if found is not self.found:
            self.found = found
            self.update()

    def viewRangeChanged(self):
        self.prepareGeometryChange()

    def boundingRect(self):
        return self.viewRect() or QRectF()

    def blocks(self, side) -> list[tuple[float, float]]:
        """The stretches in view on one side of the levels. Those that share pixels become one."""
        (left, right), pixel = self.getViewBox().viewRange()[0], self.getViewBox().viewPixelSize()[0]
        pick = (self.found.side == side) & (self.found.end >= left) & (self.found.start <= right)
        start, end = self.found.start[pick], self.found.end[pick]
        if not len(start):
            return []
        room = np.maximum(0, self.LEAST * pixel - (end - start)) / 2
        start, end = start - room, end + room
        first = np.r_[0, np.flatnonzero(start[1:] > end[:-1]) + 1]
        last = np.r_[first[1:], len(start)] - 1
        return list(zip(np.maximum(start[first], left).tolist(), np.minimum(end[last], right).tolist()))

    def paint(self, painter, *_):
        if self.found is None or not len(self.found):
            return
        box = self.boundingRect()
        for side in (-1, 0, 1):                  # a spike over the top shows inside a stretch under the bottom
            for a, b in self.blocks(side):
                painter.fillRect(QRectF(a, box.top(), b - a, box.height()), self.color)


class TrendView(pg.ViewBox):
    """Scroll zooms time, drag moves it, double-click goes back to following."""

    fit = Signal()
    clicked = Signal(float)       # a single click, at this time
    pressed = Signal(object)      # the same click, as a point on both axes

    def mouseClickEvent(self, event):
        if event.button() == Qt.LeftButton and not event.double():
            event.accept()
            spot = self.mapSceneToView(event.scenePos())
            self.clicked.emit(spot.x())
            self.pressed.emit(spot)
        else:
            super().mouseClickEvent(event)

    def mouseDoubleClickEvent(self, event):
        event.accept()
        self.fit.emit()


class TrendPlot(pg.PlotWidget):
    moved = Signal()              # the person zoomed or dragged
    keyed = Signal(object)        # a key was pressed; whoever uses it accepts the event
    pointed = Signal(float)       # the mouse is over the plot, at this time

    def __init__(self):
        self.view = TrendView()
        self.values = ValueAxis("left")
        self.times = TimeAxis("bottom")
        super().__init__(viewBox=self.view, axisItems={"left": self.values, "bottom": self.times})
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
        self.gaps, self.gap_labels, self.notes = [], [], []
        self.label_row, self.taken = 0.0, []     # where gap labels stand, and what else is up there
        self.pointer = None                      # where the mouse is, in scene pixels
        self.scene().sigMouseMoved.connect(self._point)

    def keyPressEvent(self, event):
        event.ignore()
        self.keyed.emit(event)
        if not event.isAccepted():
            super().keyPressEvent(event)

    # -- drawing ---------------------------------------------------------
    def set_log(self, on: bool):
        self.log = on
        self.values.setLogMode(False, on)

    def _fit_scale(self, q):
        if not self.log:
            return q
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(q > 0, np.log10(np.where(q > 0, q, 1)), np.nan)

    def draw(self, thinned, start, end, lock_values: bool, levels=()):
        """Levels are values that have to stay in view too, such as the Y cursors."""
        x, low, avg, high = thinned
        low, avg, high = (self._fit_scale(q) for q in (low, avg, high))
        self.view.setXRange(start, end, padding=0)
        if not lock_values:
            seen = np.concatenate([low, high, self._fit_scale(np.asarray(levels, dtype=float))])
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
            region.setZValue(-5)
            self.addItem(region)
            self.gaps.append(region)
        wide = []
        for i, region in enumerate(self.gaps):
            shown = bool(i < len(gaps) and gaps[i][1] > start and gaps[i][0] < end)
            region.setVisible(shown)
            if shown:
                a, b, text = gaps[i]
                region.setRegion((a, b))
                if b - a > (end - start) * 0.012:
                    wide.append((max(a, start), min(b, end), text))
        self._label_gaps(wide)

    def _label_gaps(self, wide):
        """One label over each gap. Labels that would touch become one for all their gaps."""
        item, (left, right), top = self.getPlotItem(), self.view.viewRange()[0], self.view.viewRange()[1][1]
        corner = item.mapFromScene(self.view.mapViewToScene(QPointF(left, top)))
        pixels = self.view.geometry().width() / (right - left)
        low = self.unit.mapRectToParent(self.unit.itemRect()).right() + LABEL_SPACE      # clear of the unit
        high = self.view.geometry().right()
        placed = []                              # [first pixel, last pixel, texts, label's left, width]
        for i, (a, b, text) in enumerate(wide):
            if i == len(self.gap_labels):
                dim = QColor(theme.PLOT)
                dim.setAlpha(150)                # readable over a line, and a spike behind it still shows
                label = pg.TextItem(color=theme.RED, anchor=(0, 1), fill=dim)
                label.setParentItem(item)
                self.gap_labels.append(label)
            new = [corner.x() + (a - left) * pixels, corner.x() + (b - left) * pixels, [text]]
            while True:
                label = self.gap_labels[len(placed)]
                label.setText(gap_text(new[2]))
                width = label.boundingRect().width()
                x = max(low, min((new[0] + new[1] - width) / 2, high - width))
                if not placed or x >= placed[-1][3] + placed[-1][4] + LABEL_SPACE:
                    break
                before = placed.pop()
                new = [before[0], new[1], before[2] + new[2]]
            placed.append([*new, x, width])
        for i, label in enumerate(self.gap_labels):
            fits = bool(i < len(placed) and placed[i][3] + placed[i][4] <= high + 1)
            label.setVisible(fits)
            if fits:
                label.setPos(placed[i][3], corner.y() + 2)
        self.label_row = corner.y() + 2
        self.clear_labels(self.taken)

    def clear_labels(self, taken):
        """Gap labels that something else would cover, such as a cursor's name, move just inside the plot."""
        self.taken = taken
        for label in self.gap_labels:
            if label.isVisible():
                height = label.boundingRect().height()
                box = QRectF(label.pos().x(), self.label_row - height, label.boundingRect().width(), height)
                covered = any(box.intersects(other) for other in taken)
                label.setPos(label.pos().x(), self.label_row + (height if covered else 0))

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
        if spot is not None and self.view.sceneBoundingRect().contains(spot):
            self.pointed.emit(self.view.mapSceneToView(spot).x())

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._point(None)

    def note_near(self, when: float):
        """The note nearest to a time, if it is within reach of the mouse."""
        near = min(self.notes, key=lambda line: abs(line.value() - when), default=None)
        if near is not None and abs(near.value() - when) <= NOTE_REACH * self.view.viewPixelSize()[0]:
            return near

    def _show_note(self):
        """Show the text of the note nearest the mouse, if one is within reach."""
        near = None
        if self.pointer is not None and self.view.sceneBoundingRect().contains(self.pointer):
            near = self.note_near(self.view.mapSceneToView(self.pointer).x())
        for line in self.notes:
            if line.label.isVisible() != (line is near):
                line.label.setVisible(line is near)

    def clear_marks(self):
        for line in self.notes:
            self.removeItem(line)
        self.notes = []

    def show_elapsed(self, on: bool):
        if on != self.times.elapsed:
            self.times.elapsed = on
            self.times.picture = None
            self.times.update()

    def set_unit(self, name: str, scale: float):
        self.unit.setText(name, size="11pt")
        if scale != self.values.unit_scale:
            self.values.unit_scale = scale
            self.values.picture = None
            self.values.update()

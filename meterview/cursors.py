"""The X1, X2, Y1 and Y2 lines on a trend plot: on or off, dragged, clicked into place or nudged.

A cursor keeps its moment or its level, in base units, whatever the plot shows.
docs/cursors.md has the rules.
"""
from __future__ import annotations

import math

import pyqtgraph as pg
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QApplication

from . import theme
from .plot import TrendPlot

NAMES = ("X1", "X2", "Y1", "Y2")
COLORS = {"X": theme.CURSOR, "Y": theme.LEVEL}
KEYS = {Qt.Key_Left: -1, Qt.Key_Down: -1, Qt.Key_Right: 1, Qt.Key_Up: 1}
TAG = (32, 22)            # pixels
GRAB = 8                  # pixels on each side of a line where it can be taken hold of


def way(event) -> int:
    """Which way a key moves a cursor: one step, ten with Shift, or 0 for any other key."""
    return KEYS.get(event.key(), 0) * (10 if event.modifiers() & Qt.ShiftModifier else 1)


class Line(pg.InfiniteLine):
    def __init__(self, cursors, name):
        super().__init__(angle=90 if name[0] == "X" else 0, movable=True)
        self.cursors, self.name = cursors, name
        self._maxMarkerSize = GRAB               # pyqtgraph's own way to make a line easier to hit
        self.setZValue(20)

    def mouseDragEvent(self, event):
        self.cursors.drag(self.name, event)

    def mouseClickEvent(self, event):
        self.cursors.click_line(self.name, event)


class Tag(pg.GraphicsObject):
    """The cursor's name at the end of its line. It can be dragged like the line."""

    def __init__(self, cursors, name):
        super().__init__(cursors.plot.getPlotItem())
        self.cursors, self.name = cursors, name
        self.setZValue(30)

    def boundingRect(self):
        return QRectF(0, 0, *TAG)

    def paint(self, painter, *_):
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(COLORS[self.name[0]]))
        painter.drawRoundedRect(self.boundingRect(), 4, 4)
        font = QFont([family.strip("'") for family in theme.MONO.split(",")])
        font.setPixelSize(14)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(theme.BG))
        painter.drawText(self.boundingRect(), Qt.AlignCenter, self.name)

    def hoverEvent(self, event):
        if not event.isExit():
            event.acceptDrags(Qt.LeftButton)

    def mouseDragEvent(self, event):
        self.cursors.drag(self.name, event)

    def mouseClickEvent(self, event):
        self.cursors.click_line(self.name, event)


class Cursors(QObject):
    """Where the four cursors are, and their lines on one plot.

    snap(name, value, past) returns the nearest place a cursor may rest: a reading's
    time, or a level the display can show. With `past`, it has to get beyond that.
    """
    changed = Signal()            # one was moved, turned on or off, or selected

    def __init__(self, plot: TrendPlot, snap):
        super().__init__(plot)
        self.plot, self.snap = plot, snap
        self.shown = False                       # the Cursors button
        self.on = dict.fromkeys(NAMES, False)
        self.at = dict.fromkeys(NAMES, None)     # kept while a cursor is off
        self.selected: str | None = None
        self.dragging: str | None = None
        self.recorded = (-math.inf, math.inf)    # the first and last reading's times
        self.lines = {name: Line(self, name) for name in NAMES}
        self.tags = {name: Tag(self, name) for name in NAMES}
        for name, line in self.lines.items():
            line.hide()
            self.tags[name].hide()
            for item in (line, self.tags[name]):
                item.setCursor(Qt.SizeHorCursor if name[0] == "X" else Qt.SizeVerCursor)
            plot.addItem(line, ignoreBounds=True)
        self._offset = QPointF()
        self._clicked = None                     # a click, until it is sure not to be a double-click
        self._wait = QTimer(self, singleShot=True, timeout=self._click)
        plot.view.pressed.connect(self._press)
        plot.view.fit.connect(self._forget_click)
        plot.view.sigRangeChanged.connect(lambda *_: self.place())
        plot.view.sigResized.connect(lambda *_: self.place())
        plot.keyed.connect(self._key)

    # -- state -------------------------------------------------------------
    def value(self, name: str) -> float | None:
        """Where a cursor is, or None if it is off or all of them are hidden."""
        return self.at[name] if self.shown and self.on[name] else None

    @property
    def levels(self) -> list[float]:
        return [y for y in (self.value("Y1"), self.value("Y2")) if y is not None]

    def show(self, on: bool):
        self.shown = on
        self._changed()

    def turn(self, name: str, on: bool):
        """On, inside what the plot shows; or off."""
        if on and not self._in_view(name):
            self.at[name] = self._start(name)
        self.on[name] = on
        if on:
            self.selected = name
        elif self.selected == name:
            self.selected = next((other for other in NAMES if self.on[other]), None)
        if not on and self.dragging == name:
            self.dragging = None
        self._changed()

    def clear(self, names=NAMES):
        for name in names:
            if self.on[name]:
                self.turn(name, False)

    def forget_levels(self):
        """Another function: the old levels mean nothing now."""
        self.clear(("Y1", "Y2"))
        self.at["Y1"] = self.at["Y2"] = None

    def put(self, name: str, value: float):
        """Move a cursor exactly here, turning it on."""
        self.at[name], self.on[name], self.selected = value, True, name
        self._changed()

    def select(self, name: str):
        if name != self.selected:
            self.selected = name
            self._changed()

    def nudge(self, steps: int):
        """Move the selected cursor by pixels, but at least to the next reading or digit."""
        name = self.selected
        if self.value(name) is None or not steps:
            return
        axis = 0 if name[0] == "X" else 1
        pixel = self.plot.view.viewPixelSize()[axis]
        there = self._from_axis(name, self._to_axis(name, self.at[name]) + steps * pixel)
        self.put(name, self.snap(name, there, self.at[name]))

    # -- places on the plot ------------------------------------------------
    def _to_axis(self, name, value) -> float:
        """A value as the plot's axis has it. NaN for a level a log axis cannot show."""
        if name[0] == "X" or not self.plot.log:
            return value
        return math.log10(value) if value > 0 else math.nan

    def _from_axis(self, name, spot) -> float:
        return 10 ** spot if name[0] == "Y" and self.plot.log else spot

    def _in_view(self, name) -> bool:
        low, high = self.plot.view.viewRange()[0 if name[0] == "X" else 1]
        return self.at[name] is not None and bool(low <= self._to_axis(name, self.at[name]) <= high)

    def _start(self, name) -> float:
        """The first cursor of a pair starts a third of the way in, the second at two thirds."""
        low, high = self.plot.view.viewRange()[0 if name[0] == "X" else 1]
        if name[0] == "X":                       # where there are readings, if any are shown
            first, last = max(low, self.recorded[0]), min(high, self.recorded[1])
            low, high = (first, last) if first < last else (low, high)
        return self.snap(name, self._from_axis(name, low + (high - low) * int(name[1]) / 3), None)

    def _changed(self):
        self.place()
        self.changed.emit()

    def place(self):
        """Put the lines and their names where they belong now."""
        item, view = self.plot.getPlotItem(), self.plot.view
        ends = {}
        for name, line in self.lines.items():
            shown = self.value(name) is not None and self._in_view(name)
            line.setVisible(shown)
            self.tags[name].setVisible(shown)
            if shown:
                chosen = name == self.selected
                pen = self._pen(name, 2.4 if chosen else 1.5)
                if line.pen != pen:
                    line.setPen(pen)
                    line.setHoverPen(self._pen(name, 2.4))
                spot = self._to_axis(name, self.at[name])
                line.setValue(spot)
                (left, right), (_, top) = view.viewRange()
                corner = QPointF(spot, top) if name[0] == "X" else QPointF(right, spot)
                ends[name] = item.mapFromScene(view.mapViewToScene(corner))
                self.tags[name].setZValue(31 if chosen else 30)
        width, height = TAG
        for name, x in self._apart({n: p.x() for n, p in ends.items() if n[0] == "X"}, width):
            self.tags[name].setPos(x - width / 2, ends[name].y() - height - 4)
        for name, y in self._apart({n: p.y() for n, p in ends.items() if n[0] == "Y"}, height):
            self.tags[name].setPos(ends[name].x() - 18, y - height / 2)
        self.plot.clear_labels([self.tags[n].mapRectToParent(self.tags[n].boundingRect()) for n in ends])

    @staticmethod
    def _pen(name, width):
        return pg.mkPen(COLORS[name[0]], width=width, dash=[6 / width, 4 / width])      # 6 pixels on, 4 off

    @staticmethod
    def _apart(spots: dict, size: float):
        """Both names stay readable when their lines are close."""
        if len(spots) == 2:
            (a, p), (b, q) = sorted(spots.items(), key=lambda pair: pair[1])
            push = max(0.0, (size + 2 - (q - p)) / 2)
            return [(a, p - push), (b, q + push)]
        return list(spots.items())

    # -- mouse and keys ----------------------------------------------------
    def drag(self, name: str, event):
        if event.button() != Qt.LeftButton:
            event.ignore()                       # the plot's own
            return
        event.accept()
        view, axis = self.plot.view, 0 if name[0] == "X" else 1
        if event.isStart():
            spot = self._to_axis(name, self.at[name])
            line = view.mapViewToScene(QPointF(spot, 0) if name[0] == "X" else QPointF(0, spot))
            self._offset = line - event.buttonDownScenePos()
            self.dragging = name
        elif self.dragging != name:              # it was turned off in the middle
            return
        spot = view.mapSceneToView(event.scenePos() + self._offset)
        low, high = view.viewRange()[axis]
        there = self._from_axis(name, min(max((spot.x(), spot.y())[axis], low), high))
        if event.isFinish():
            self.dragging = None
        self.put(name, self.snap(name, there, None))

    def click_line(self, name: str, event):
        if event.button() == Qt.LeftButton:
            event.accept()
            if not event.double():
                self.select(name)

    def _press(self, spot):
        """The plot was clicked. A second click may still follow, so wait before moving anything."""
        name = self.selected
        if self.value(name) is None or self.plot.note_near(spot.x()):
            return
        self._clicked = name, self._from_axis(name, spot.x() if name[0] == "X" else spot.y())
        self._wait.start(QApplication.doubleClickInterval())

    def _forget_click(self):
        self._wait.stop()
        self._clicked = None

    def _click(self):
        (name, there), self._clicked = self._clicked, None
        if self.value(name) is not None:
            self.put(name, self.snap(name, there, None))

    def _key(self, event):
        if way(event) and self.value(self.selected) is not None:
            self.nudge(way(event))
            event.accept()

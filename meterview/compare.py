"""The Compare screen: recordings laid over each other, shifted, and measured against one of them."""
from __future__ import annotations

import html
import math
import re
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSlider, QStyledItemDelegate,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import theme
from .data import number_text
from .link import Link
from .live import LivePage, Toolbar, choices, label, span_text
from .meters.base import PREFIX
from .plot import Band, TrendPlot, ValueAxis
from .runs import (NO_PERCENT, Measures, Pair, Run, Scale, base_offset, flatten, even, has_pattern, load,
                   only_the_log_saw, scale_for, spread, study)

VIEWS = ["As measured", "Difference", "Shape only"]
PARTS = [("Whole recording", "whole"), ("Only what the plot shows", "shown"), ("Skip the first 10 min", "skip")]
STEPS = [0.1, 0.2, 0.5, 1, 2, 6, 12, 30, 60, 120, 300, 600]          # seconds a shift button moves
SHORT = 600               # under this many seconds a trend per hour would only mislead
ROW, MOST_ROWS, PAD = 45, 4, 9


def shift_text(seconds: float, step: float) -> str:
    text = number_text(seconds / 60, 1) + " min" if step >= 6 else number_text(seconds, 1) + " s"
    return text if text.startswith("−") or not float(text.split()[0]) else "+" + text


def thin_line(x, y, start, end, columns):
    """Few enough points to draw, keeping every column's lowest and highest in their order."""
    a = max(0, int(np.searchsorted(x, start)) - 1)
    b = min(len(x), int(np.searchsorted(x, end, side="right")) + 1)
    x, y = x[a:b], y[a:b]
    if len(x) <= 4 * columns:
        return x, y
    group = np.minimum(((x - x[0]) / max(x[-1] - x[0], 1e-9) * columns).astype(int), columns - 1)
    first = np.flatnonzero(np.r_[True, np.diff(group) > 0])
    keep = set()
    for i, j in zip(first, np.r_[first[1:], len(x)]):
        part = y[i:j]
        blank = np.isnan(part)
        if blank.any():
            keep.add(i + int(np.argmax(blank)))
        if not blank.all():
            keep.update((i + int(np.nanargmin(part)), i + int(np.nanargmax(part))))
    keep = np.array(sorted(keep))
    return x[keep], y[keep]


class RunTable(QTableWidget):
    """As tall as its rows, up to four. Gives way to the plot when the window is short."""

    def tall(self, rows):
        bar = 12 if self.horizontalHeader().length() > self.viewport().width() else 0
        return QSize(300, 34 + ROW * max(1, min(rows, self.rowCount())) + bar)

    def sizeHint(self):
        return self.tall(MOST_ROWS)

    def minimumSizeHint(self):
        return self.tall(2)


class Cells(QStyledItemDelegate):
    """Paints the row's own background, which a styled table otherwise ignores, and leaves room at the sides."""

    def sizeHint(self, option, index):
        return super().sizeHint(option, index) + QSize(2 * PAD, 0)

    def paint(self, painter, option, index):
        if back := index.data(Qt.BackgroundRole):
            painter.fillRect(option.rect, back)
        painter.fillRect(QRect(option.rect.left(), option.rect.bottom(), option.rect.width(), 1), QColor(theme.LINE))
        option.rect.adjust(PAD, 0, 0, -1)
        super().paint(painter, option, index)


class FaintBand(Band):
    """A log's lowest to highest, in the color of its line."""

    def __init__(self, color: str):
        super().__init__()
        self.color = QColor(color)
        self.color.setAlpha(48)

    def paint(self, painter, *_):
        painter.fillPath(self.path, self.color)


class ComparePlot(TrendPlot):
    """TrendPlot's frame, zoom and gap labels, with any number of lines and a scale on each side."""

    def __init__(self):
        super().__init__()
        for item in (self.band, self.high, self.low, self.average):
            item.hide()
        self.times.elapsed = self.times.minutes = True
        inner = self.getPlotItem()
        self.other_values = ValueAxis("right")
        self.other_values.setWidth(74)
        inner.setAxisItems({"left": self.values, "bottom": self.times, "right": self.other_values})
        self.other_view = pg.ViewBox(enableMenu=False)
        self.other_view.setMouseEnabled(False, False)
        self.other_view.setDefaultPadding(0)
        self.other_view.setZValue(-20)
        inner.scene().addItem(self.other_view)
        self.other_values.linkToView(self.other_view)
        self.other_view.setXLink(self.view)
        self.view.sigResized.connect(self._match)
        self.other_unit = pg.LabelItem(justify="right", color=theme.SOFT)
        self.other_unit.setParentItem(inner)
        self.missed = pg.TextItem(anchor=(0, 0.5))
        self.missed.setZValue(30)
        self.addItem(self.missed)
        self.missed.hide()
        self.drawn = []
        self.show_other(None)
        self._match()

    def _match(self):
        self.other_view.setGeometry(self.view.sceneBoundingRect())
        self.other_unit.setPos(self.view.geometry().right() - self.other_unit.itemRect().width(), 2)

    def show_other(self, scale: Scale | None):
        self.showAxis("right", scale is not None)
        self.other_unit.setText(scale.name if scale else "", size="11pt")
        if scale:
            self.other_values.unit_scale = PREFIX[scale.prefix]
            self.other_values.picture = None
            self.other_values.update()
        self.getPlotItem().layout.activate()
        self._match()

    def draw_lines(self, lines, start, end):
        """lines: (x, y, low, high, color, width, on the right), the last on top."""
        for box, item in self.drawn:
            box.removeItem(item)
        self.drawn = []
        self.view.setXRange(start, end, padding=0)
        columns = max(100, int(self.view.width()) // 2)
        for right, box in ((False, self.view), (True, self.other_view)):
            seen = []
            for x, y, low, high, color, width, side in lines:
                if side != right:
                    continue
                tx, ty = thin_line(x, y, start, end, columns)
                seen.append(ty)
                if low is not None:
                    band = FaintBand(color)
                    near = (x >= start - (end - start)) & (x <= end + (end - start))
                    band.set_data(x[near], low[near], high[near], (0, 1))
                    self._put(box, band)
                    inside = (x >= start) & (x <= end)
                    seen += [low[inside], high[inside]]
                self._put(box, pg.PlotCurveItem(tx, ty, pen=pg.mkPen(color, width=width), connect="finite"))
            seen = np.concatenate(seen) if seen else np.empty(0)
            seen = seen[np.isfinite(seen)]
            if len(seen):
                bottom, top = float(seen.min()), float(seen.max())
                room = (top - bottom) * 0.08 or max(abs(top) * 0.01, 1e-12)
                box.setYRange(bottom - room, top + room, padding=0)

    def _put(self, box, item):
        box.addItem(item, ignoreBounds=True)
        self.drawn.append((box, item))

    def show_missed(self, when=0.0, value=0.0, text=""):
        """'Only the meter caught this', beside the peak."""
        (a, b), (low, high) = self.view.viewRange()
        shown = bool(text and a <= when <= b and low <= value <= high)
        self.missed.setVisible(shown)
        if shown:
            self.missed.setHtml(f"<b style='color:{theme.WHITE}'>Only the meter caught this</b><br>"
                                f"<span style='color:#c9d1da'>{html.escape(text)}</span>")
            left = when < (a + b) / 2                       # write on the side with more room
            gap = 12 * self.view.viewPixelSize()[0]
            self.missed.setAnchor((0 if left else 1, 0.2 if value > (low + high) / 2 else 0.8))
            self.missed.setPos(when + (gap if left else -gap), value)


class ComparePage(QWidget):
    def __init__(self, link: Link, live: LivePage, folder: Path):
        super().__init__()
        self.setObjectName("page")
        self.link, self.live, self.folder = link, live, folder
        self.runs: list[Run] = []
        self.colors: dict[Run, str] = {}
        self.hidden: set[Run] = set()
        self.reference: Run | None = None
        self.picked: Run | None = None           # the one the slider moves
        self.shifts: dict[tuple[Run, Run], float] = {}
        self.pairs: dict[tuple[Run, Run], Pair] = {}
        self.view, self.whole = VIEWS[0], True   # whole: the plot shows everything
        self.recording: Path | None = None       # the file started from this screen
        self.named = False                       # the person typed a name: stop suggesting
        self.said = ""
        self._build()
        live.recorded.connect(self.on_recorded)
        self.show_all()

    # -- layout ------------------------------------------------------------
    def _build(self):
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._side())
        main = QVBoxLayout()
        main.setContentsMargins(24, 18, 24, 18)
        main.setSpacing(12)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.headline, self.detail = label("", "headline"), label("")
        for item in (self.headline, self.detail):
            item.setTextFormat(Qt.PlainText)
            item.setMinimumWidth(1)
            words.addWidget(item)
        main.addLayout(words)
        views = QHBoxLayout()
        views.addLayout(choices(self, [(v, v) for v in VIEWS], self.view, self.set_view))
        views.addSpacing(16)
        self.view_help = label("", "small")
        self.view_help.setMinimumWidth(1)
        views.addWidget(self.view_help, 1)
        main.addLayout(views)
        self.plot = ComparePlot()
        self.plot.setMinimumHeight(200)
        self.plot.setAccessibleName("The recordings laid over each other")
        self.plot.moved.connect(self.on_moved)
        self.plot.view.fit.connect(self.fit)
        main.addWidget(self.plot, 1)
        main.addWidget(self._shift_row())
        main.addWidget(self._table())
        self.help = label("", "small")
        self.help.setMinimumWidth(1)
        main.addWidget(self.help)
        row.addLayout(main, 1)

    def _shift_row(self):
        bar, row, more = Toolbar(), QHBoxLayout(), QHBoxLayout()       # two rows when the window is narrow
        row.setSpacing(14)
        more.setSpacing(14)
        bar.row.setSpacing(14)
        self.shift_name = label("Shift")
        self.earlier, self.later = QPushButton("−"), QPushButton("+")
        for button, way, name in ((self.earlier, -1, "Shift earlier"), (self.later, 1, "Shift later")):
            button.setFixedWidth(44)
            button.setAutoRepeat(True)
            button.setAccessibleName(name)
            button.clicked.connect(lambda _=False, w=way: self.set_shift(self.shift(self.picked) + w * self.step))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("Shift")
        self.slider.valueChanged.connect(lambda v: self.set_shift(v * self.step))
        self.shift_value = label("", "mono")
        self.shift_value.setMinimumWidth(92)
        self.align_button = QPushButton("Auto align all", clicked=self.auto_align)
        self.align_button.setProperty("role", "accent")
        self.zero_button = QPushButton("No shift", clicked=self.no_shift)
        self.match_text = label("", "soft")
        self.match_text.setMinimumWidth(150)
        for item in (self.shift_name, self.earlier):
            row.addWidget(item)
        row.addWidget(self.slider, 1)
        for item in (self.later, self.shift_value):
            row.addWidget(item)
        for item in (self.align_button, self.zero_button, self.match_text):
            more.addWidget(item)
        self.slider.setMinimumWidth(160)
        more.addStretch()
        bar.row.addLayout(row, 1)
        bar.row.addLayout(more)
        return bar

    def _table(self):
        self.table = RunTable(0, 8, objectName="runs")
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(ROW)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setShowGrid(False)
        self.table.setItemDelegate(Cells(self.table))
        self.table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        head = self.table.horizontalHeader()
        head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        head.setFixedHeight(32)
        head.setSectionsClickable(False)
        head.setMinimumSectionSize(36)
        head.setSectionResizeMode(QHeaderView.ResizeToContents)
        for column in (0, 7):
            head.setSectionResizeMode(column, QHeaderView.Fixed)
        self.table.setColumnWidth(7, 40)
        self.table.cellClicked.connect(lambda r, _: self.pick(self.order()[r]))
        return self.table

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()

    def fit_columns(self):
        """The name gets the room the numbers leave, but never too little to read."""
        rest = sum(self.table.columnWidth(i) for i in range(1, 8))
        names = [cell.sizeHint().width() for i in range(self.table.rowCount()) if (cell := self.table.cellWidget(i, 0))]
        self.table.setColumnWidth(0, max([220, *names, self.table.viewport().width() - rest]))
        self.table.updateGeometry()

    def _side(self):
        side = QWidget(objectName="side")
        side.setAttribute(Qt.WA_StyledBackground)
        col = QVBoxLayout(side)
        col.setContentsMargins(24, 22, 24, 22)
        col.setSpacing(8)

        def words(text, role="small"):
            made = label(text, role)
            made.setWordWrap(True)
            made.setTextFormat(Qt.PlainText)
            col.addWidget(made)
            return made
        self.add_button = QPushButton("Add recordings", objectName="go", clicked=self.ask_add)
        col.addWidget(self.add_button)
        words("Live recordings, meter logs, or any CSV with a time column and a value column.")
        self.trouble = words("", "trouble")
        col.addSpacing(10)
        self.against, self.part = QComboBox(), QComboBox()
        for name, box in (("Compare against", self.against), ("Part to compare", self.part)):
            col.addWidget(label(name, "soft"))
            box.setAccessibleName(name)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            col.addWidget(box)
            col.addSpacing(8)
        for name, value in PARTS:
            self.part.addItem(name, value)
        self.against.activated.connect(lambda i: self.set_reference(self.runs[i]))
        self.part.activated.connect(lambda _: self.show_numbers())
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {theme.LINE};")
        col.addWidget(rule)
        col.addSpacing(8)
        col.addWidget(label("Name the next recording", "soft"))
        self.next_name = QLineEdit("Run 1")
        self.next_name.setAccessibleName("Name the next recording")
        self.next_name.setMaxLength(60)
        self.next_name.textEdited.connect(lambda _: setattr(self, "named", True))
        col.addWidget(self.next_name)
        col.addWidget(label("Record for", "soft"))
        self.how_long = QComboBox()
        self.how_long.setAccessibleName("Record for")
        self.how_long.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        col.addWidget(self.how_long)
        self.rec_button = QPushButton("Start recording", clicked=self.toggle_recording)
        col.addWidget(self.rec_button)
        col.addStretch()
        col.addSpacing(14)
        words("Recordings can start at different times and have different lengths. "
              "Shifting moves the line, not the saved file.")
        area = QScrollArea(widgetResizable=True, frameShape=QScrollArea.NoFrame)   # for short windows
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFixedWidth(306)
        area.setWidget(side)
        return area

    # -- the list of recordings --------------------------------------------
    def order(self) -> list[Run]:
        """The reference first, then the others as they were added."""
        return [self.reference] + [r for r in self.runs if r is not self.reference] if self.runs else []

    def ask_add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add recordings", str(self.folder),
                                                "Recordings (*.csv *.bin);;All files (*)")
        if paths:
            self.add([Path(p) for p in paths])

    def add(self, paths: list[Path]):
        troubles = []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for path in paths:
                if len(self.runs) == len(theme.RUNS):
                    troubles.append(f"Only {len(theme.RUNS)} recordings fit. Remove one first.")
                    break
                try:
                    run = load(path)
                except ValueError as error:
                    troubles.append(f"{path.name}: {error}")
                    continue
                except OSError as error:
                    troubles.append(f"Could not open {path.name}: {error.strerror}")
                    continue
                if any(r.path == run.path for r in self.runs):
                    troubles.append(f"{run.name} is already here.")
                    continue
                if any(r.name == run.name for r in self.runs):
                    run.name = path.stem
                self.colors[run] = next(c for c in theme.RUNS if c not in self.colors.values())
                self.runs.append(run)
                self.reference = self.reference or run
                self.picked = run if run is not self.reference else None
        finally:
            QApplication.restoreOverrideCursor()
        self.said = "\n\n".join(troubles)
        self.whole = True
        self.show_all()

    def remove(self, run: Run):
        """Take it off the screen. Its file stays where it is."""
        self.runs.remove(run)
        self.colors.pop(run)
        self.hidden.discard(run)
        for kept in (self.shifts, self.pairs):
            for key in [k for k in kept if run in k]:
                del kept[key]
        if run is self.reference:
            self.reference = self.runs[0] if self.runs else None
        self.pick_another()
        self.said = ""
        self.whole = True
        self.show_all()

    def pick_another(self):
        if self.picked is self.reference or self.picked not in self.runs:
            self.picked = next((r for r in self.runs if r is not self.reference), None)

    def pick(self, run: Run):
        if run is not self.reference:
            self.picked = run
            self.show_all()

    def set_reference(self, run: Run):
        before, self.reference = self.reference, run
        if self.picked is run:
            self.picked = before
        self.pick_another()
        self.whole = True
        self.show_all()

    def show_run(self, run: Run, on: bool):
        (self.hidden.discard if on else self.hidden.add)(run)
        self.draw()
        self.show_numbers()

    # -- positions ---------------------------------------------------------
    def pair(self, run: Run) -> Pair:
        key = (self.reference, run)
        if key not in self.pairs:
            self.pairs[key] = Pair(*key)
        return self.pairs[key]

    def shift(self, run: Run | None) -> float:
        return self.shifts.get((self.reference, run), 0.0)

    def offset(self, run: Run) -> float:
        """Where the run's first reading sits on the plot, whose zero is the reference's."""
        return 0.0 if run is self.reference else base_offset(self.reference, run) + self.shift(run)

    @property
    def step(self) -> float:
        if not self.picked:
            return 1.0
        return min(STEPS, key=lambda s: abs(math.log(s * 300 / max(self.pair(self.picked).reach, 0.1))))

    def set_shift(self, seconds: float):
        if self.picked:
            reach = self.pair(self.picked).reach
            self.shifts[self.reference, self.picked] = min(reach, max(-reach, round(seconds, 3)))
            self.show_shift()
            self.draw()
            self.show_numbers()

    def auto_align(self):
        for run in self.runs:
            if run is not self.reference:
                best = self.pair(run).best()
                self.shifts[self.reference, run] = 0.0 if best is None else best - base_offset(self.reference, run)
        self.show_shift()
        self.draw()
        self.show_numbers()

    def no_shift(self):
        self.shifts = {key: s for key, s in self.shifts.items() if key[0] is not self.reference}
        self.show_shift()
        self.draw()
        self.show_numbers()

    def show_shift(self):
        run, step = self.picked, self.step
        for item in (self.earlier, self.later, self.slider, self.align_button, self.zero_button):
            item.setEnabled(run is not None)
        color = self.colors[run] if run else theme.SOFT
        self.shift_name.setText(f"Shift {self.short_name(run, 24)}" if run else "Shift")
        self.shift_name.setStyleSheet(f"color: {color}; font-weight: 600;")
        self.slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ height: 6px; border: 1px solid {theme.EDGE}; border-radius: 4px; background: {theme.FIELD}; }}"
            f"QSlider::sub-page:horizontal {{ background: {color}; border-radius: 4px; }}"
            f"QSlider::handle:horizontal {{ background: {color}; width: 16px; margin: -6px 0; border-radius: 8px; }}")
        self.slider.blockSignals(True)
        many = int(self.pair(run).reach / step) if run else 1
        self.slider.setRange(-many, many)
        self.slider.setValue(round(self.shift(run) / step))
        self.slider.blockSignals(False)
        self.shift_value.setText(shift_text(self.shift(run), step) if run else "")
        if not run:
            self.match_text.setText("")
        elif self.pair(run).known:
            self.match_text.setText(f"Pattern match {self.pair(run).at(self.offset(run)):.0%}")
        else:
            self.match_text.setText("No pattern to align")

    # -- the plot ----------------------------------------------------------
    def set_view(self, view: str):
        self.view = view
        self.draw()
        self.show_numbers()

    def fit(self):
        self.whole = True
        self.draw()
        self.show_numbers()

    def on_moved(self):
        self.whole = False
        self.draw()
        if self.part.currentData() == "shown":
            self.show_numbers()

    def scale(self, unit: str) -> Scale:
        return scale_for([r for r in self.runs if r.unit == unit])

    def right_unit(self) -> str | None:
        """The one other unit that gets the scale on the right: the picked recording's, or the first."""
        if self.view != "As measured":
            return None
        others = [r.unit for r in ([self.picked] if self.picked else []) + self.runs
                  if r.unit != self.reference.unit and r not in self.hidden]
        return others[0] if others else None

    def is_drawn(self, run: Run) -> bool:
        if run in self.hidden or (self.view == "Difference" and run is self.reference):
            return False
        return self.view == "Shape only" or run.unit in (self.reference.unit, self.right_unit())

    def values(self, run: Run):
        """The run's line, and its band if it is a log, as this view shows them."""
        lines = [run.y, run.low, run.high] if run.is_log else [run.y]
        if self.view == "Difference":
            there = np.interp(run.x + self.offset(run), self.reference.x, self.reference.y, np.nan, np.nan)
            lines = [q - there for q in lines]
        elif self.view == "Shape only":
            if "shape" not in run.cache:
                step = max(run.length / 4000, run.spacing)
                flat, mean, slope, middle = flatten(even(run, step), step)
                size = spread(flat)
                if not has_pattern(flat, run.resolution):       # do not blow noise up to full height
                    size = max(8 * size, run.resolution) or 1.0
                run.cache["shape"] = mean, slope, middle, size
            mean, slope, middle, size = run.cache["shape"]
            lines = [(q - mean - slope * (run.x - middle)) / size for q in lines]
        return lines if run.is_log else [lines[0], None, None]

    def draw(self):
        drawn = [r for r in self.runs if self.is_drawn(r)] if self.runs else []
        for axis in (self.plot.values, self.plot.times):
            axis.setStyle(showValues=bool(drawn) and not (axis is self.plot.values and self.view == "Shape only"))
        self.plot.show_missed()
        right = self.right_unit() if self.runs else None
        self.view_help.setText({
            "As measured": "Real values on one scale" if right is None else "Real values, with the other unit on the right",
            "Difference": f"Each recording minus {self.short_name(self.reference)}" if self.reference else "",
            "Shape only": "Trend and size removed, so patterns can be matched even in different units"}[self.view])
        if not drawn:
            self.plot.draw_lines([], 0, 1)
            self.plot.draw_gaps([], 0, 1)
            self.plot.set_unit("", 1.0)
            self.plot.show_other(None)
            return
        if self.whole:
            start = min(self.offset(r) for r in drawn)
            end = max(self.offset(r) + r.length for r in drawn)
            if self.view == "Difference" and start < self.reference.length and end > 0:
                start, end = max(start, 0.0), min(end, self.reference.length)      # there is no line outside it
        else:
            start, end = self.plot.view.viewRange()[0]
        scale = self.scale(self.reference.unit)
        name = {"As measured": scale.name, "Difference": f"{scale.name}, above or below {self.short_name(self.reference)}",
                "Shape only": "Every recording drawn at the same height"}[self.view]
        self.plot.set_unit(html.escape(name), 1.0 if self.view == "Shape only" else PREFIX[scale.prefix])
        self.plot.show_other(self.scale(right) if right is not None else None)
        drawn.sort(key=lambda r: r is self.picked)              # the picked one on top
        self.plot.draw_lines([(r.x + self.offset(r), *self.values(r), self.colors[r], 2.4 if r is self.picked else 1.5,
                               right is not None and r.unit == right) for r in drawn], start, end)
        marked = self.picked if self.picked in drawn else self.reference if self.reference in drawn else None
        gaps = [(a + self.offset(marked), b + self.offset(marked), f"{why}, {span_text(b - a)}")
                for a, b, why in marked.blanks] if marked else []
        self.plot.draw_gaps(gaps, start, end)
        self.mark_missed(drawn)

    def mark_missed(self, drawn):
        """Point out the furthest peak that a log has and a live recording of that moment does not."""
        if self.view != "As measured":
            return
        found = [(abs(m.value - study(log).average), m, log) for log in drawn if log.is_log and log.unit == self.reference.unit
                 for live in drawn if (m := only_the_log_saw(log, live))]
        if found:
            _, m, log = max(found, key=lambda f: f[0])
            more = f", and {m.more} more" if m.more else ""
            self.plot.show_missed(m.when + self.offset(log), m.value, f"{m.kind} {self.scale(log.unit).text(m.value)}{more}")

    # -- the numbers -------------------------------------------------------
    def short_name(self, run: Run, most: int = 40) -> str:
        return run.name if len(run.name) <= most else run.name[:most // 2 - 1] + "…" + run.name[-(most // 2):]

    def studied(self, run: Run) -> Measures | None:
        part = self.part.currentData()
        if part == "skip":
            return study(run, 600)
        if part == "shown" and self.runs:
            start, end = self.plot.view.viewRange()[0]
            return study(run, start - self.offset(run), end - self.offset(run))
        return study(run)

    def studied_length(self, run: Run) -> float:
        part = self.part.currentData()
        if part == "skip":
            return run.length - 600
        if part == "shown":
            start, end = self.plot.view.viewRange()[0]
            return min(run.length, end - self.offset(run)) - max(0.0, start - self.offset(run))
        return run.length

    def trend(self, run: Run, m: Measures, scale: Scale, extra: int) -> tuple[float, str]:
        """How fast it changes, and over what: per hour, or over all of a short recording."""
        length = self.studied_length(run)
        if length < SHORT:
            return m.per_hour * length / 3600, f" in {span_text(length)}"
        return m.per_hour, ""

    def show_numbers(self):
        self.show_words()
        order = self.order()
        against = "Against" if not order else f"Against {order[0].name}" if len(order[0].name) <= 12 else "Against reference"
        self.table.setHorizontalHeaderLabels(["Recording", "Average", against,
                                              "Trend per hour", "Lowest", "Highest", "Repeats every", ""])
        for row, run in enumerate(order):
            for column, text in enumerate(self.cells(run), 1):
                item = self.table.item(row, column)
                if item is None:
                    item = QTableWidgetItem()
                    self.table.setItem(row, column, item)
                item.setText(text)
        self.fit_columns()

    def cells(self, run: Run) -> list[str]:
        m, scale = self.studied(run), self.scale(run.unit)
        if m is None:
            return ["Not in this part", "", "", "", "", ""]
        extra = 1 if scale.decimals < 3 else 0                  # an average knows more than one reading
        if run is self.reference:
            against = "Reference"
        elif run.unit != self.reference.unit:
            against = "Right scale" if run.unit == self.right_unit() else "Other unit"
        elif (r := self.studied(self.reference)) is None:
            against = "-"
        else:
            against = scale.signed(m.average - r.average, extra)
            if run.unit not in NO_PERCENT and abs(r.average) > 5 * self.reference.resolution:
                share = number_text((m.average - r.average) / abs(r.average) * 100, 1)
                against += f", {share if share.startswith('−') else '+' + share}%"
        change, over = self.trend(run, m, scale, extra)
        return [scale.text(m.average, extra), against, "Steady" if m.steady else scale.signed(change, extra) + over,
                scale.number(m.low), scale.number(m.high) + (" and OL" if run.overload else ""),
                "No pattern" if m.period is None else f"{m.period / 60:.1f} min" if m.period >= 60 else f"{m.period:.1f} s"]

    def show_words(self):
        """The headline: which recording differs most, and how."""
        ref = self.reference
        if len(self.runs) < 2:
            self.headline.setText("Add another recording" if ref else "Add recordings to compare")
            self.detail.setText(f"There is nothing to compare {self.short_name(ref)} with yet." if ref else "Two or more, from any day.")
            return
        r = self.studied(ref)
        others = [(run, m) for run in self.runs if run is not ref and run.unit == ref.unit and (m := self.studied(run))]
        scale = self.scale(ref.unit)
        if r is None or not others:
            same = any(run.unit == ref.unit for run in self.runs if run is not ref)
            self.headline.setText("Nothing to compare in this part" if same else f"Nothing else here is in {scale.name}"
                                  if ref.unit else "The unit is not known")
            self.detail.setText("Choose another part." if same else "Shape only can still match patterns in different units.")
            return
        extra = 1 if scale.decimals < 3 else 0
        slope = lambda m: 0.0 if m.steady else m.per_hour

        def far(pair):
            run, m = pair
            hours = min(self.studied_length(run), self.studied_length(ref)) / 3600
            return max(abs(m.average - r.average), abs(slope(m) - slope(r)) * hours)
        run, m = max(others, key=far)
        name, against = self.short_name(run), self.short_name(ref)
        apart = m.average - r.average
        level = abs(apart) < max(run.resolution, ref.resolution) / 2 or not float(scale.number(abs(apart), extra))
        if level and m.steady and r.steady:
            self.headline.setText(f"No clear difference from {against}")
        else:
            self.headline.setText(f"{name} differs {'most ' if len(others) > 1 else ''}from {against}")
        said = "Its average is the same" if level else f"Its average is {scale.text(abs(apart), extra)} {'lower' if apart < 0 else 'higher'}"

        def way(which, measured):
            if measured.steady:
                return "holds steady"
            change, over = self.trend(which, measured, scale, extra)
            return f"{'falls' if change < 0 else 'rises'} {scale.text(abs(change), extra)}{over or ' per hour'}"
        if m.steady and r.steady:
            self.detail.setText(f"{said}. Both hold steady.")
        else:
            self.detail.setText(f"{said}. It {way(run, m)}, while {against} {way(ref, r)}.")

    # -- everything --------------------------------------------------------
    def show_all(self):
        self.against.clear()
        self.against.addItems([r.name for r in self.runs])
        self.against.setEnabled(bool(self.runs))
        if self.reference:
            self.against.setCurrentIndex(self.runs.index(self.reference))
        if not self.named:
            taken = [int(n[1]) for r in self.runs if (n := re.fullmatch(r"Run (\d+)", r.name))]
            self.next_name.setText(f"Run {max(taken + [len(self.runs)]) + 1}")
        self.fill_lengths()
        self.show_rows()
        self.show_shift()
        self.draw()
        self.show_numbers()
        notes = [f"{r.name}: {r.notice}" for r in self.runs if r.notice]
        self.trouble.setText("\n\n".join(([self.said] if self.said else []) + notes))
        self.trouble.setVisible(bool(self.trouble.text()))
        self.help.setText("Pick a name to shift that recording. Untick one to hide it. × takes it off the list, not off the disk."
                          if self.runs else "")

    @staticmethod
    def blank_text(run: Run) -> str:
        """What the line leaves blank, such as '2 gaps', so it is known even when not picked."""
        over = sum(why == "Overload" for *_, why in run.blanks)
        gaps = len(run.blanks) - over
        count = lambda n, what: f"{n} {what}{'' if n == 1 else 's'}"
        return ", ".join([count(gaps, "gap")] * bool(gaps) + [count(over, "overload")] * bool(over))

    def show_rows(self):
        order = self.order()
        self.table.setRowCount(0)
        self.table.setRowCount(len(order))
        for row, run in enumerate(order):
            color, on = self.colors[run], run is self.picked
            back = theme.PANEL if on else theme.BG
            cell = QWidget()
            cell.setAttribute(Qt.WA_StyledBackground)
            cell.setObjectName("cell")
            cell.setStyleSheet(f"QWidget#cell {{ background: {back}; border-bottom: 1px solid {theme.LINE}; }}")
            line = QHBoxLayout(cell)
            line.setContentsMargins(12, 0, 12, 0)
            line.setSpacing(12)
            tick = QCheckBox(checked=run not in self.hidden)
            tick.setAccessibleName(f"Show {run.name} on the plot")
            tick.setStyleSheet(
                f"QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {theme.EDGE}; border-radius: 3px; background: {theme.FIELD}; }}"
                f"QCheckBox::indicator:checked {{ background: {color}; border-color: {color}; image: url({theme.CHECK}); }}"
                f"QCheckBox::indicator:focus {{ border: 2px solid {theme.CURSOR}; }}")
            tick.toggled.connect(lambda on, r=run: self.show_run(r, on))
            mark = QFrame()
            mark.setFixedSize(22, 4)
            mark.setStyleSheet(f"background: {color};")
            name = QPushButton(self.short_name(run, 32))
            name.setProperty("role", "run")
            name.setToolTip(str(run.path))
            name.clicked.connect(lambda _=False, r=run: self.pick(r))
            for item in (tick, mark):
                line.addWidget(item)
            line.addWidget(name, 1)
            if run.blanks:
                line.addWidget(label(self.blank_text(run), "trouble"))
            self.table.setCellWidget(row, 0, cell)
            for column in range(1, 8):
                item = QTableWidgetItem()
                item.setBackground(QColor(back))
                self.table.setItem(row, column, item)
            gone = QPushButton("×")
            gone.setProperty("role", "run")
            gone.setStyleSheet(f"background: {back}; border: 0; border-bottom: 1px solid {theme.LINE}; border-radius: 0; text-align: center;")
            gone.setToolTip("Take it off this list. The file stays.")
            gone.setAccessibleName(f"Remove {run.name} from the list")
            gone.clicked.connect(lambda _=False, r=run: self.remove(r))
            self.table.setCellWidget(row, 7, gone)

    # -- recording the next one --------------------------------------------
    def fill_lengths(self):
        keep = self.how_long.currentIndex()
        self.how_long.clear()
        if self.reference:
            self.how_long.addItem(f"{span_text(self.reference.length)}, same length", self.reference.length)
        else:
            self.how_long.addItem("1 hour", 3600)
        for text, seconds in (("10 minutes", 600), ("8 hours", 28800), ("Until I stop it", None)):
            self.how_long.addItem(text, seconds)
        self.how_long.setCurrentIndex(max(0, keep))

    def refresh(self):
        """Called often by the window: the meter comes and goes, and the clock runs."""
        mine = self.live.recorder is not None and self.live.recorder.path == self.recording
        busy = self.live.recorder is not None and not mine
        ready = self.link.running and not self.live.lost and self.live.last is not None
        self.rec_button.setEnabled(mine or (ready and not busy))
        self.rec_button.setToolTip("" if ready or mine else "Connect to the meter first")
        self.rec_button.setText(f"Stop recording, {self.live.rec_time.text()}" if mine
                                else "Live is recording" if busy else "Start recording")
        for item in (self.next_name, self.how_long):
            item.setEnabled(not mine)

    def toggle_recording(self):
        if self.live.recorder:
            self.live.stop_recording("Stopped by you")
            return
        name = re.sub(r"[^\w .+()-]", "_", self.next_name.text()).strip(" .") or "Run"
        if not self.live.start_recording(name):
            self.said = f"Could not start a file in {self.folder}."
            self.show_all()
            return
        recorder = self.live.recorder
        self.recording = recorder.path
        if seconds := self.how_long.currentData():
            self.live.record_until = recorder.started.timestamp() + seconds
        self.live.show_recording(recorder.started.timestamp())
        self.refresh()

    def on_recorded(self, path: Path):
        """A recording ended. If it was started here, lay it over the others."""
        if path != self.recording:
            return
        self.recording = None
        self.add([path])
        if self.named:
            self.next_name.setText(re.sub(r"\d+$", lambda n: str(int(n[0]) + 1), self.next_name.text()))
        self.refresh()

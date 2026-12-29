"""What the cursors measured, as text: the three columns under the plot and the flagged list.

docs/cursors.md has the rules, and measure.py the math.
"""
from __future__ import annotations

import datetime as dt
import math
import threading
import time
import traceback

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QObject, QSize, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHeaderView, QLineEdit, QScrollArea, QTableView,
                               QWidget)

from . import measure
from .measure import ABOVE, BELOW, BETWEEN, OUTSIDE, Flags, Summary
from .widgets import label, span_text

RULES = [("Off", None), ("Above Y1", ABOVE), ("Below Y1", BELOW),
         ("Outside Y1 and Y2", OUTSIDE), ("Between Y1 and Y2", BETWEEN)]
RULE_NAMES = {rule: name for name, rule in RULES}
NEEDS = {None: (), ABOVE: ("Y1",), BELOW: ("Y1",), OUTSIDE: ("Y1", "Y2"), BETWEEN: ("Y1", "Y2")}
PEAKS = {ABOVE: "Highest", BELOW: "Lowest", OUTSIDE: "Furthest", BETWEEN: "Lowest to highest"}
MOST = "up to "            # a record does not say for how long it was past a level
COLUMN = 265              # pixels a column of measurements needs
REST = 5                  # after measuring in the background, wait this many times as long as it took


# -- numbers as text ---------------------------------------------------------
def duration_text(seconds: float) -> str:
    """'0.25 s', '35.0 s', '6 min 10 s', '2 h 05 min 10 s', '3 d 04 h 05 min'."""
    if round(seconds, 1) < 60:
        return f"{seconds:.2f} s" if round(seconds, 2) < 10 else f"{seconds:.1f} s"
    whole = round(seconds)
    if whole < 3600:
        return span_text(whole)
    if whole < 86400:
        return f"{whole // 3600} h {whole % 3600 // 60:02d} min {whole % 60:02d} s"
    return f"{whole // 86400} d {whole % 86400 // 3600:02d} h {whole % 3600 // 60:02d} min"


def hertz_text(hertz: float) -> str:
    """Three figures, in Hz, mHz or µHz."""
    scale, unit = next(((s, u) for s, u in ((1, "Hz"), (1e-3, "mHz")) if hertz >= s), (1e-6, "µHz"))
    value = hertz / scale
    return f"{value:.{min(6, max(0, 2 - math.floor(math.log10(value))))}f} {unit}"


def moment_text(t: float, brief=False) -> str:
    """Clock time to a tenth, with the day if it is not today. `brief` leaves out the tenth then."""
    moment = dt.datetime.fromtimestamp(t)
    day = "" if moment.date() == dt.date.today() else f"{moment:%b} {moment.day} "
    return f"{day}{moment:%H:%M:%S}" + ("" if day and brief else f".{moment.microsecond // 100000}")


def share_text(share: float) -> str:
    percent = round(100 * share)
    if share > 0 and percent == 0:
        return "<1%"
    return ">99%" if share < 1 and percent == 100 else f"{percent}%"


def signed(text: str, value: float) -> str:
    """A plus sign on a rise, but not on what is shown as zero."""
    return f"+{text}" if value > 0 and any(c in "123456789" for c in text.split(" ")[0]) else text


# -- measuring ---------------------------------------------------------------
class Worker(QObject):
    """Does long measuring in the background, one job at a time, so the screen never waits for it."""

    done = Signal(object)                        # what the job returned
    _ended = Signal(object, float)

    def __init__(self, parent):
        super().__init__(parent)
        self.busy, self.waiting, self.free_at = False, None, 0.0
        self._ended.connect(self._end)

    def ask(self, job, urgent: bool) -> bool:
        """Start a job. An urgent one waits for its turn, and replaces one that already waits.

        One that is not urgent is refused, False, while busy or resting: ask again later.
        """
        if self.busy:
            if urgent:
                self.waiting = job
            return urgent
        if not urgent and time.monotonic() < self.free_at:
            return False
        self.busy = True
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return True

    def _run(self, job):
        began, result = time.monotonic(), None
        try:
            result = job()
        except Exception:                        # or it would look busy for good
            traceback.print_exc()
        try:
            self._ended.emit(result, time.monotonic() - began)
        except RuntimeError:
            pass                                 # the window was closed meanwhile

    def _end(self, result, took):
        self.busy, self.free_at = False, time.monotonic() + REST * took
        if result is not None:
            self.done.emit(result)
        job, self.waiting = self.waiting, None
        if job:
            self.ask(job, True)


# -- the columns under the plot ----------------------------------------------
class Panel(QWidget):
    """Time, readings and level: side by side, or fewer in a row when the window is narrow."""

    def __init__(self, noun="reading"):
        super().__init__()
        self.noun, self.moment = noun, moment_text             # a log without clock times writes its moments another way
        self.average, self.most = ("Avg ", MOST) if noun == "record" else ("", "")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setVerticalSpacing(14)
        self.names, self.values, self.boxes = {}, {}, {}
        self.time = self._column("Time, X1 and X2", "time", [
            ("X1", "X1"), ("X2", "X2"), ("between", "Time between"), ("frequency", "Frequency, 1 / time"),
            ("change", "Change, X1 to X2")])
        self.readings = self._column(f"All {noun}s shown", "bold", [
            ("high", "Highest"), ("average", "Average"), ("low", "Lowest"), ("peak", "Peak to peak"),
            ("period", "Pattern repeats every"), ("repeats", "Pattern frequency"), ("overloads", "Overloads")])
        self.level = self._column("Level, Y1 and Y2", "level", [
            ("Y1", "Y1"), ("Y2", "Y2"), ("difference", "Difference"), ("flagged", "Flagged")])
        self.columns, self.across = (self.time, self.readings, self.level), 0
        self.arrange(3)

    def _column(self, title, role, rows):
        column = QWidget()
        grid = QGridLayout(column)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(5)
        column.heading = label(title, role)
        grid.addWidget(column.heading, 0, 0, 1, 2)
        for i, (key, text) in enumerate(rows, 1):
            self.names[key] = label(text, "soft")
            grid.addWidget(self.names[key], i, 0)
            if key in ("Y1", "Y2"):
                value = self.boxes[key] = QLineEdit(placeholderText="Off", alignment=Qt.AlignRight)
                value.setProperty("role", "level")
                value.setFixedWidth(120)
                value.setAccessibleName(f"{key} level")
            else:
                value = self.values[key] = label("", "mono")
                value.setTextInteractionFlags(Qt.TextSelectableByMouse)
                value.setWordWrap(True)          # a long one takes a second line; none is ever cut off
                value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if key in ("X1", "X2"):              # a long text beside a short name: it may use the whole row
                value.setContentsMargins(26, 0, 0, 0)
                grid.addWidget(value, i, 0, 1, 2)
            else:
                grid.addWidget(value, i, 1, Qt.AlignRight if key in self.boxes else Qt.Alignment())
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(len(rows) + 1, 1)
        return column

    def arrange(self, across: int):
        if across == self.across:
            return
        self.across = across
        for i, column in enumerate(self.columns):
            self.grid.addWidget(column, i // across, i % across)
        for i in range(len(self.columns)):
            self.grid.setColumnStretch(i, 1 if i < across else 0)

    def minimumSizeHint(self):
        return QSize(COLUMN, super().minimumSizeHint().height())             # so it can become narrow enough to wrap

    def resizeEvent(self, event):
        super().resizeEvent(event)
        gap = 40 if self.width() >= 3 * 320 + 80 else 20
        self.grid.setHorizontalSpacing(gap)
        self.arrange(max(1, min(3, (self.width() + gap) // (COLUMN + gap))))

    def _set(self, **texts):
        for key, text in texts.items():
            if self.values[key].text() != text:
                self.values[key].setText(text)

    def show_time(self, spots: list, text):
        """Each spot is None when that cursor is off, or its time and the reading there, None in a gap.

        `text` turns a value into what the display would show.
        """
        for key, spot in zip(("X1", "X2"), spots):
            if spot is None:
                self._set(**{key: "Off"})
            else:
                when, value = spot
                shown = f"No {self.noun}" if value is None else "OL" if math.isnan(value) else self.average + text(value)
                self._set(**{key: f"{shown} at {self.moment(when, brief=True)}"})
        if None in spots:
            self._set(between="Needs X1 and X2", frequency="Needs X1 and X2", change="Needs X1 and X2")
            return
        (t1, a), (t2, b) = spots
        rate = measure.frequency(t2 - t1)
        self._set(between=duration_text(abs(t2 - t1)),
                  frequency="Needs some time between" if math.isnan(rate) else hertz_text(rate),
                  change=f"Needs two {self.noun}s" if a is None or b is None or math.isnan(b - a)
                  else signed(text(b - a), b - a))

    def show_readings(self, got: Summary | None, between: bool, flagging: bool, text):
        self.readings.heading.setText(f"{self.noun.capitalize()}s between X1 and X2" if between else f"All {self.noun}s shown")
        for key, name in (("high", "high"), ("average", "average"), ("low", "low"), ("peak", "peak_to_peak")):
            value = getattr(got, name, math.nan)
            self._set(**{key: "Measuring" if got is None else f"No {self.noun}s" if math.isnan(value) else text(value)})
        found = got is not None and got.repeat == measure.FOUND
        self._set(period="Measuring" if got is None else duration_text(got.period) if found
                  else "Too fast to measure" if got.repeat == measure.TOO_FAST else "No repeat found",
                  repeats=hertz_text(measure.frequency(got.period)) if found else "–")
        count = got.overloads if got else 0
        for item in (self.names["overloads"], self.values["overloads"]):
            item.setVisible(count > 0)
        if count:
            self._set(overloads=f"{count:,}, may be past a level" if flagging else f"{count:,}, not counted")

    def show_level(self, y1: float | None, y2: float | None, rule, found: Flags | None, text):
        self._set(difference="Needs Y1 and Y2" if None in (y1, y2) else text(abs(y2 - y1)))
        self.names["flagged"].setText(RULE_NAMES[rule] if rule else f"Flag {self.noun}s")
        lacks = lacking(rule, y1, y2)
        self._set(flagged="Off" if not rule else lacks or ("Measuring" if found is None else times_text(found, self.most)))


def lacking(rule, y1, y2) -> str:
    """'Needs Y1' when the rule cannot work without it."""
    off = [name for name, y in (("Y1", y1), ("Y2", y2)) if name in NEEDS[rule] and y is None]
    return f"Needs {' and '.join(off)}" if off else ""


def times_text(found: Flags, most="") -> str:
    if not len(found):
        return "None"
    lasted = f"{duration_text(found.time)}, {share_text(found.share)}"
    if most:                                     # a longer text: if it wraps, then only before the time
        lasted = lasted.replace(" ", "\u00a0")
    return f"{len(found):,}×, {most}{lasted}"


# -- the flagged tab ---------------------------------------------------------
class FlagList(QAbstractTableModel):
    """The stretches, newest first. Texts are made only for the rows on the screen, so any number is fine."""

    def __init__(self, parent):
        super().__init__(parent)
        self.found, self.rule, self.text, self.message = None, None, str, ""
        self.moment, self.most = moment_text, ""

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else max(1, len(self.found) if self.found else 0)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 3

    def headerData(self, section, way, role=Qt.DisplayRole):
        if way == Qt.Horizontal and role == Qt.DisplayRole:
            return ("Started", "Lasted", PEAKS.get(self.rule, ""))[section]
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignLeft | Qt.AlignVCenter)

    def data(self, index, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if not self.found:
            return (self.message, "", "")[index.column()]
        i, found = len(self.found) - 1 - index.row(), self.found
        if index.column() == 0:
            return self.moment(float(found.start[i]))
        if index.column() == 1:
            return self.most + duration_text(float(found.end[i] - found.start[i]))
        low, high, side = self.text(float(found.low[i])), self.text(float(found.high[i])), found.side[i]
        if self.rule == BETWEEN:
            return f"{low.split(' ')[0]} to {high}"
        peak = high if side > 0 else low
        return peak if self.rule != OUTSIDE else f"{'Above' if side > 0 else 'Below'}, {peak}"


class FlagTable(QTableView):
    def __init__(self):
        super().__init__(objectName="flagged")
        self.list = FlagList(self)
        self.setModel(self.list)
        self.verticalHeader().hide()
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.verticalHeader().setDefaultSectionSize(36)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        head = self.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.Fixed)
        head.setSectionResizeMode(2, QHeaderView.Stretch)
        head.setSectionsClickable(False)
        head.setFixedHeight(32)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for column, part, least in ((0, 0.20, 175), (1, 0.26, 150)):
            self.setColumnWidth(column, max(least, int(part * self.width())))

    def show_flags(self, found: Flags | None, rule, message: str, text):
        """Fill the list, keeping in place what the person scrolled to."""
        model, bar = self.list, self.verticalScrollBar()
        row, before = bar.value(), model.found
        held = before.start[len(before) - 1 - row] if row and before and row < len(before) else None
        model.beginResetModel()
        model.found, model.rule, model.message, model.text = found, rule, message, text
        model.endResetModel()
        if held is not None and found:
            self.doItemsLayout()                 # or the scroll bar still has its old length
            bar.setValue(len(found) - 1 - int(np.searchsorted(found.start, held)))
        if found:                                # nothing joins rows in a full list
            self.clearSpans()
        elif self.columnSpan(0, 0) != 3:
            self.setSpan(0, 0, 1, 3)


class Lower(QScrollArea):
    """What is under the plot. In a short window it scrolls, so the plot keeps its height."""

    LEAST = 150

    def __init__(self, inside: QWidget):
        super().__init__(widgetResizable=True, frameShape=QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWidget(inside)

    def sizeHint(self):
        return QSize(560, self._needs())

    def minimumSizeHint(self):
        return QSize(560, min(self.LEAST, self._needs()))

    def _needs(self) -> int:
        """The height of everything inside at this width, with the lines that long texts wrap to."""
        inside = self.widget()
        if inside.layout().hasHeightForWidth():
            return inside.layout().totalHeightForWidth(self.viewport().width())
        return inside.sizeHint().height()

    def _fit(self):
        if self.widget().minimumHeight() != self._needs():
            self.widget().setMinimumHeight(self._needs())
            self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def eventFilter(self, watched, event):
        done = super().eventFilter(watched, event)
        if watched is self.widget() and event.type() == QEvent.LayoutRequest:
            self._fit()                          # the columns wrapped, or a row came or went
        return done

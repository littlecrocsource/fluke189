"""The Live screen: reading, trend, recording and events."""
from __future__ import annotations

import datetime as dt
import math
import time
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView,
                               QInputDialog, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)
from PySide6.QtGui import QColor

from . import measure, theme
from .data import Conversion, Recorder, Series, Stats, number_text
from .link import Link
from .measure import reading_at
from .measuring import CursorPage
from .meters.base import PREFIX, Reading
from .panel import FlagTable, Lower, Worker
from .widgets import Toolbar, choices, clock, combo, label, restyle, span_text

SPANS = [("1 min", 60), ("10 min", 600), ("1 hour", 3600), ("8 hours", 28800), ("All", None)]
SHAPES = [("Band", "Band"), ("Lines", "Lines")]       # lowest, average and highest, drawn two ways
RATES = [("0.25 s", 0.25), ("1 s", 1), ("10 s", 10), ("1 min", 60)]
STOPS = [("Never", None), ("1 hour", 3600), ("8 hours", 28800), ("24 hours", 86400)]
RATE_HINT = "Live view gets about 4 readings a second. Shorter spikes only show in the meter's own log."
AT_ONCE = 200_000         # readings measured without the background: about 15 ms
BAND_PARTS = 60           # the band's lowest and highest cover this fraction of the time shown


class LivePage(CursorPage):
    recorded = Signal(object)     # the path of a recording that just ended

    def __init__(self, link: Link, folder: Path):
        super().__init__()
        self.setObjectName("page")
        self.link, self.folder = link, folder
        self.settings = QSettings("meterview", "meterview")
        self.series, self.stats = Series(), Stats()
        self.last: Reading | None = None
        self.last_time = 0.0
        self.problem = ""
        self.recorder: Recorder | None = None
        self.record_until = None
        self.conversion = Conversion()
        self.span, self.follow, self.paused = 600, True, False
        self.drawn = 0.0                         # the moment the plot was last drawn for
        self.generation = 0                  # goes up when the plot starts again
        self.measured = None                     # what was last measured: see measure()
        self.asked, self.wanted, self.order = None, None, 0
        self.unit = None
        self.overloading = False
        self.gap_event = None
        self.name = "meter"
        self.events: list[list] = []            # [time, kind, text, color]
        self._build()
        link.reading.connect(self.on_reading)
        link.problem.connect(self.on_problem)
        self.timer = QTimer(self, interval=200, timeout=self.refresh)
        self.timer.start()

    # -- layout ------------------------------------------------------------
    def _build(self):
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._side())
        main = QVBoxLayout()
        main.setContentsMargins(24, 18, 24, 18)
        main.setSpacing(12)
        main.addWidget(self._toolbar())
        self.make_plot()
        main.addWidget(self.make_cursor_row())
        self.plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)      # takes what is left, never less than that
        self.worker = Worker(self)
        self.worker.done.connect(self.on_measured)
        self.plot.setAccessibleName("Trend of the readings over time")
        self.plot.moved.connect(self.on_moved)
        self.plot.view.fit.connect(self.fit)
        main.addWidget(self.plot, 1)
        under = QHBoxLayout()
        self.hint = label("Scroll to zoom, drag to move, double-click to follow again", "small")
        self.hint.setMinimumWidth(1)
        under.addStretch()
        under.addWidget(self.hint)
        main.addLayout(under)
        inside = QWidget(objectName="page")
        below = QVBoxLayout(inside)
        below.setContentsMargins(0, 0, 0, 0)
        below.setSpacing(8)
        below.addWidget(self.make_measurements())
        below.addLayout(self._tables())
        self.lower = Lower(inside)
        main.addWidget(self.lower)
        row.addLayout(main, 1)
        self.cursors.changed.connect(self.on_cursors)
        self.show_cursors()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.lower.setMaximumHeight(max(Lower.LEAST, self.height() // 2))        # the plot comes first
        self.fit_cursor_row()
        self.show_hint()

    def show_hint(self):
        self.hint.setVisible(self.width() >= 1400 and not self.cursors.shown)
        self.rate_hint.setVisible(self.width() >= (900 if self.flag_tab.isChecked() else 1250))

    def _side(self):
        side = QWidget(objectName="side")
        side.setAttribute(Qt.WA_StyledBackground)
        col = QVBoxLayout(side)
        col.setContentsMargins(24, 22, 24, 22)
        col.setSpacing(8)
        self.now_title = label("Reading now", "soft")
        self.now = label("- - -", name="now")
        self.now_unit = label(" ", name="unit")
        self.lost_help = label("Connect to the meter to begin.")
        self.lost_help.setWordWrap(True)
        for item in (self.now_title, self.now, self.now_unit, self.lost_help):
            col.addWidget(item)
        col.addSpacing(8)

        self.as_measured = QPushButton("As measured", checkable=True, checked=True)
        self.converted = QPushButton("Converted", checkable=True)
        both, group = QHBoxLayout(), QButtonGroup(self)
        both.setSpacing(4)
        for button in (self.as_measured, self.converted):
            group.addButton(button)
            both.addWidget(button)
        self.converted.toggled.connect(self.on_convert)
        col.addLayout(both)
        self.convert_row = QWidget()
        line = QGridLayout(self.convert_row)
        line.setContentsMargins(0, 0, 0, 0)
        self.convert_name = label("1 mV equals", "soft")
        self.factor = QLineEdit(self.settings.value("factor", "100"))
        self.factor.setAccessibleName("Converted value for one unit")
        self.to_unit = QLineEdit(self.settings.value("to_unit", "mA"))
        self.to_unit.setAccessibleName("Converted unit")
        self.to_unit.setFixedWidth(66)
        self.convert_help = label("For a clamp, shunt, probe or divider. The file keeps the original reading too.", "small")
        self.convert_help.setWordWrap(True)
        line.addWidget(self.convert_name, 0, 0)
        line.addWidget(self.factor, 0, 1)
        line.addWidget(self.to_unit, 0, 2)
        line.addWidget(self.convert_help, 1, 0, 1, 3)
        self.factor.textChanged.connect(self.read_conversion)
        self.to_unit.textChanged.connect(self.read_conversion)
        self.convert_row.hide()
        col.addWidget(self.convert_row)
        col.addSpacing(10)

        grid = QGridLayout()
        grid.setVerticalSpacing(8)
        self.max, self.avg, self.min = label("-", name="max"), label("-", "mono"), label("-", name="min")
        for i, (name, value) in enumerate((("Maximum", self.max), ("Average", self.avg), ("Minimum", self.min))):
            grid.addWidget(label(name, "soft"), i, 0)
            grid.addWidget(value, i, 1, Qt.AlignRight)
        col.addLayout(grid)
        reset = QPushButton("Reset these", clicked=self.reset_stats)
        col.addWidget(reset)
        col.addSpacing(10)

        grid = QGridLayout()
        grid.addWidget(label("Read every", "soft"), 0, 0)
        grid.addWidget(label("Stop after", "soft"), 0, 1)
        grid.addWidget(combo(RATES, 0.25, self.link.set_interval, "Read every"), 1, 0)
        self.stop_after = combo(STOPS, None, lambda _: self.set_stop_time(), "Stop recording after")
        grid.addWidget(self.stop_after, 1, 1)
        col.addLayout(grid)
        col.addStretch()

        line = QHBoxLayout()
        self.rec_title, self.rec_time = label("Not recording"), label("", "mono")
        line.addWidget(self.rec_title)
        line.addStretch()
        line.addWidget(self.rec_time)
        col.addLayout(line)
        self.rec_file = label("Readings are saved only while recording.", "small")
        self.rec_file.setWordWrap(True)
        self.rec_file.setTextInteractionFlags(Qt.TextSelectableByMouse)
        col.addWidget(self.rec_file)
        self.rec_button = QPushButton("Start recording", objectName="go", clicked=self.toggle_recording, enabled=False)
        col.addWidget(self.rec_button)
        area = QScrollArea(widgetResizable=True, frameShape=QScrollArea.NoFrame)   # for short windows
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFixedWidth(306)
        area.setWidget(side)
        return area

    def _toolbar(self):
        self.toolbar = Toolbar()
        bar = QHBoxLayout()
        bar.setSpacing(16)
        bar.addLayout(choices(self, SPANS, self.span, self.set_span))
        bar.addLayout(choices(self, SHAPES, "Band", self.set_style))
        bar.addStretch()
        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.axis = combo([("Axis: auto", "auto"), ("Axis: locked", "locked"), ("Axis: log", "log")],
                                "auto", self.set_axis, "Vertical axis")
        self.cursor_button = QPushButton("Cursors", checkable=True, toggled=lambda on: self.cursors.show(on))
        self.note_button = QPushButton("Add note", clicked=self.ask_note)
        self.pause_button = QPushButton("Pause", checkable=True, toggled=self.set_pause)
        self.pause_button.setToolTip("Holds the plot still. Reading and recording carry on.")
        for item in (self.axis, self.cursor_button, self.note_button, self.pause_button,
                     QPushButton("Save image", clicked=self.save_image)):
            tools.addWidget(item)
        tools.insertStretch(0)
        self.toolbar.row.addLayout(bar)
        self.toolbar.row.addLayout(tools)
        return self.toolbar

    def _tables(self):
        col = QVBoxLayout()
        col.setSpacing(4)
        top, group = QHBoxLayout(), QButtonGroup(self)
        top.setSpacing(20)
        self.event_tab = QPushButton("Events", checkable=True, checked=True)
        self.reading_tab = QPushButton("All readings", checkable=True)
        self.flag_tab = QPushButton("Flagged", checkable=True, visible=False)
        for tab in (self.event_tab, self.reading_tab, self.flag_tab):
            tab.setProperty("role", "tab")
            group.addButton(tab)
            top.addWidget(tab)
            tab.toggled.connect(lambda on: self.show_tab() if on else None)
        top.addStretch()
        self.rate_hint = label(RATE_HINT, "small")
        self.rate_hint.setMinimumWidth(1)
        top.addWidget(self.rate_hint)
        col.addLayout(top)
        self.table = QTableWidget(0, 3)
        self.table.horizontalHeader().hide()
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setShowGrid(False)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.Fixed)
        head.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 130)
        self.table.setColumnWidth(1, 220)
        self.flag_table = FlagTable()
        self.flag_table.hide()
        for table in (self.table, self.flag_table):
            table.setFixedHeight(4 * 36)
            col.addWidget(table)
        return col

    # -- numbers -----------------------------------------------------------
    @property
    def converting(self) -> bool:
        return bool(self.converted.isChecked() and self.unit and self.conversion.applies(self.unit))

    def shown(self, value: float) -> tuple[str, str]:
        """A value as text, and its unit, the way the display should show it."""
        if math.isnan(value):
            return "OL", self.unit_name()
        if self.converting:
            return number_text(self.conversion(value), self.digits()), self.conversion.unit
        return number_text(value / PREFIX[self.last.prefix if self.last else ""], self.digits()), self.unit_name()

    def digits(self) -> int:
        """Digits after the point, as the display has them now."""
        decimals = (self.last or Reading(0, "")).decimals
        if self.converting:
            return max(0, min(7, decimals - math.floor(math.log10(self.conversion.factor) + 1e-9)))
        return decimals

    def unit_name(self) -> str:
        if self.converting:
            return self.conversion.unit
        return (self.last.prefix + self.last.unit) if self.last else ""

    def text(self, value: float) -> str:
        if math.isnan(value):
            return "-"
        number, unit = self.shown(value)
        return f"{number} {unit.split(' ')[0]}"

    def plot_scale(self) -> float:
        """Base units for each unit on the plot's axis."""
        if self.converting:
            return PREFIX[self.conversion.source_prefix] / self.conversion.factor
        return PREFIX[self.last.prefix] if self.last else 1.0

    # -- from the meter ----------------------------------------------------
    @property
    def quiet_limit(self) -> float:
        return max(3.0, 2.5 * self.link.interval)

    @property
    def lost(self) -> bool:
        return self.link.running and time.time() - self.last_time > self.quiet_limit

    def on_problem(self, text):
        self.problem = text

    def on_reading(self, t: float, got: Reading):
        self.problem = ""
        before = self.series.t[-1] if self.series.n else t
        gap = t - before > self.quiet_limit      # also true after a disconnect
        if gap and self.last_time:
            self.end_gap(t)
        if got.unit != self.unit:
            if self.unit is not None:
                self.log_event(t, "Function changed", f"{self.unit or 'Unknown'} to {got.unit}. The plot starts again.")
                self.series.clear()
                self.generation += 1
                self.measured = None
                self.stats.reset()
                self.plot.clear_marks()
                self.cursors.forget_levels()
                gap = False
            self.unit = got.unit
        self.last, self.last_time = got, t
        self.series.append(t, got.value, gap)
        if got.overload != self.overloading:
            self.overloading = got.overload
            self.log_event(t, "Overload" if got.overload else "Back in range", "" if got.overload else self.text(got.value), theme.RED)
        self.watch_peaks(t, got.value)
        self.stats.add(got.value)
        if self.recorder:
            self.save(lambda: self.recorder.add(t, got.value, got.unit))

    def watch_peaks(self, t, value):
        """Log a new highest or lowest, but only one that stands out."""
        s = self.stats
        if math.isnan(value) or s.count < 40:
            return
        step = max(0.2 * (s.high - s.low), 5 * PREFIX[self.last.prefix] * 10 ** -self.last.decimals)
        kind = "New maximum" if value > s.high + step else "New minimum" if value < s.low - step else ""
        if not kind:
            return
        color = theme.AMBER if kind == "New maximum" else theme.LOW
        recent = next((e for e in self.events if e[1] == kind and t - e[0] < 5), None)
        if recent:                               # still climbing: update that line
            recent[2] = self.text(value)
            self.fill_table()
        else:
            self.log_event(t, kind, self.text(value), color)

    def end_gap(self, t):
        length = span_text(t - self.last_time)
        text = f"Gap of {length}, left blank in the plot"
        if self.gap_event:
            self.gap_event[2] = text
            self.gap_event = None
            self.fill_table()
        else:
            self.log_event(self.last_time, "No reading", text, theme.RED)

    def log_event(self, t, kind, text, color=theme.TEXT):
        made = [t, kind, text, color]
        self.events.insert(0, made)
        del self.events[500:]
        self.fill_table()
        return made

    # -- drawing -----------------------------------------------------------
    def refresh(self):
        now = time.time()
        lost = self.lost
        if lost and self.last_time and not self.gap_event:
            self.gap_event = self.log_event(self.last_time, "No reading", "", theme.RED)
            if self.recorder:
                self.save(lambda: self.recorder.note(self.last_time, "no reading"))
        if self.gap_event:
            why = "paused while the meter's log downloads" if self.link.downloading else "still trying the meter"
            self.gap_event[2] = f"{span_text(now - self.last_time)} so far, {why}"
            if self.event_tab.isChecked():
                self.fill_table()
        self.show_reading(now, lost)
        self.show_recording(now)
        if not self.paused and self.series.n:
            self.draw(now)
        elif self.series.n:
            self.measure()
        if self.reading_tab.isChecked() and not self.paused:
            self.fill_table()

    def show_reading(self, now, lost):
        live = self.link.running and not lost and self.last is not None
        if live:
            number, unit = self.shown(self.last.value)
            self.now_title.setText("Reading now")
            self.now.setText(number)
            self.now_unit.setText(unit)
        else:
            self.now.setText("- - -")
            if self.last_time and self.link.running:
                self.now_title.setText(f"No reading for {span_text(now - self.last_time)}")
                self.lost_help.setText(f"Last reading was {self.text(self.last.value)} at {clock(self.last_time)}. "
                                       f"{self.problem} " + ("Recording" if self.recorder else "It") + " resumes by itself.")
            else:
                self.now_title.setText("Reading now")
                self.lost_help.setText(self.problem or ("Looking for the meter." if self.link.running
                                                        else "Connect to the meter to begin."))
        self.lost_help.setVisible(not live)
        if self.now.property("lost") != (not live):
            self.now.setProperty("lost", not live)
            restyle(self.now)
        for box, value in ((self.max, self.stats.high), (self.avg, self.stats.average), (self.min, self.stats.low)):
            box.setText(self.text(value))
        self.rec_button.setEnabled(self.last is not None or self.recorder is not None)
        self.note_button.setEnabled(self.last is not None)

    def draw(self, now):
        self.drawn = now
        first = self.series.t[0]
        self.cursors.recorded = (first, self.series.t[-1])
        end = now if self.link.running else self.series.t[-1]
        if self.follow:
            if self.span is None:
                start, end = first, max(end, first + 10)
            else:
                start = max(first, end - self.span)
                end = start + self.span
        else:
            start, end = self.plot.view.viewRange()[0]
        width = max(100, int(self.plot.view.width()))
        thin = self.series.thin(start, end, width // 2, (end - start) / BAND_PARTS)
        self.plot.set_unit(self.unit_name(), self.plot_scale())
        # while a level is dragged the axis holds still, or it would run away from the mouse
        still = self.axis.currentData() == "locked" or self.cursors.dragging in ("Y1", "Y2")
        self.plot.draw(thin, start, end, still, self.cursors.levels)
        gaps = [(a, b, "No reading, " + span_text(b - a)) for a, b in self.series.gaps[-200:]]
        if self.gap_event:
            gaps.append((self.last_time, now, f"No reading, {span_text(now - self.last_time)} so far"))
        self.plot.draw_gaps(gaps, start, end)
        self.show_levels()
        self.measure()

    def show_tab(self):
        flags = self.flag_tab.isChecked()
        self.table.setVisible(not flags)
        self.flag_table.setVisible(flags)
        self.show_hint()
        if flags:
            self.show_measured()
        else:
            self.rate_hint.setText(RATE_HINT)
            self.fill_table()

    def fill_table(self):
        if self.flag_tab.isChecked():
            return                               # that list fills itself: show_measured()
        if self.event_tab.isChecked():
            rows = [(clock(t), kind, text, color) for t, kind, text, color in self.events[:200]]
            if not rows:
                rows = [("", "Nothing yet", "Gaps, overloads, new peaks and your notes appear here.", theme.SOFT)]
        else:
            n = self.series.n
            rows = []
            for i in range(n - 1, max(-1, n - 201), -1):
                t = self.series.t[i]
                number, unit = self.shown(self.series.v[i])
                rows.append((f"{clock(t)}.{int(t % 1 * 100):02d}", f"{number} {unit}", "", theme.TEXT))
        self.table.setRowCount(len(rows))
        for r, (when, kind, text, color) in enumerate(rows):
            for c, value in enumerate((when, kind, text)):
                item = self.table.item(r, c)
                if item is None:
                    item = QTableWidgetItem()
                    self.table.setItem(r, c, item)
                item.setText(value)
                item.setForeground(QColor(color if c == 1 else theme.TEXT))

    # -- cursors -----------------------------------------------------------
    @property
    def filled(self) -> bool:
        return self.series.n > 0

    def snap_time(self, when: float, past: float | None) -> float:
        i, t = reading_at(self.series, when), self.series.t
        if i is None:                            # in a gap or outside the recording: exactly there
            return when
        up = past is not None and when > past
        if past is not None and (t[i] <= past if up else t[i] >= past):
            i = min(max(i + (1 if up else -1), 0), self.series.n - 1)
        return float(t[i])

    def on_cursors(self):
        self.show_cursors()
        if self.paused and self.series.n and not self.cursors.dragging:      # nothing else would fit the axis
            self.draw(self.drawn)
        self.measure()

    # -- measurements ------------------------------------------------------
    def set_rule(self, rule):
        super().set_rule(rule)
        if rule:
            self.flag_tab.setChecked(True)

    def on_rule(self, on: bool):
        """The tab is there only while readings are being flagged."""
        if not on and self.flag_tab.isChecked():
            self.event_tab.setChecked(True)
        self.flag_tab.setVisible(on)
        self.show_hint()

    def measure(self):
        """Measure again if the readings, the cursors or the rule changed since the last time.

        A long range is measured in the background, and the last numbers stay until it is done.
        """
        if not (self.cursors.shown and self.series.n):
            self.shade.show_flags(None)
            return
        between, start, end = self.asked_range()
        ready, levels = self.ready_rule()
        a, b = measure.readings_between(self.series, start, end)
        wanted = self.generation, a, b, ready, *levels
        if wanted != self.wanted:
            series, part, order = self.series.frozen(), self.generation, self.order + 1

            def job():
                return (order, part, between, ready, measure.summary(series, start, end),
                        measure.flags(series, start, end, ready, *levels) if ready else None)

            if b - a <= AT_ONCE:
                self.wanted, self.order = wanted, order
                self.on_measured(job())
                return
            # what the person changed cannot wait, but new readings alone can
            asked = self.generation, between, between and (start, end), ready, levels, self.span, self.follow or (start, end)
            if self.worker.ask(job, asked != self.asked):
                self.wanted, self.order, self.asked = wanted, order, asked
        self.show_measured()

    def on_measured(self, result):
        order, part, *_ = result
        if part == self.generation and (self.measured is None or order > self.measured[0]):
            self.measured = result
            self.show_measured()

    def show_list(self, title, where, found, rule, message):
        self.flag_tab.setText(title)
        if self.flag_tab.isChecked():
            self.rate_hint.setText(where)
            self.flag_table.show_flags(found, rule, message, self.text)

    def at_cursor(self, name: str):
        """The time and the reading at an X cursor: None if it is off, and no value inside a gap."""
        when = self.cursors.value(name)
        if when is None:
            return None
        i = reading_at(self.series, when)
        return (when, None) if i is None else (float(self.series.t[i]), float(self.series.v[i]))

    # -- controls ----------------------------------------------------------
    def set_span(self, seconds):
        self.span = seconds
        self.fit()

    def fit(self):
        self.follow = True
        if self.series.n:
            self.draw(time.time())

    def on_moved(self):
        self.follow = False
        if self.series.n:
            self.draw(time.time())

    def set_style(self, style):
        self.plot.shape = style
        if self.series.n:
            self.draw(time.time())

    def set_axis(self, mode):
        self.plot.set_log(mode == "log")
        if self.series.n:
            self.draw(time.time())

    def set_pause(self, on):
        self.paused = on
        self.pause_button.setText("Resume" if on else "Pause")

    def reset_stats(self):
        self.stats.reset()

    def on_convert(self, on):
        if on and self.last:
            self.conversion.source_prefix, self.conversion.source_unit = self.last.prefix, self.last.unit
        self.convert_row.setVisible(on)
        self.read_conversion()

    def read_conversion(self):
        try:
            factor = float(self.factor.text().replace(",", "."))
        except ValueError:
            factor = 0.0
        good = factor > 0 and math.isfinite(factor)
        if self.factor.property("bad") != (not good):
            self.factor.setProperty("bad", not good)
            restyle(self.factor)
        if good:
            self.conversion.factor = factor
            self.settings.setValue("factor", self.factor.text())
        self.conversion.unit = self.to_unit.text().strip()
        self.settings.setValue("to_unit", self.conversion.unit)
        self.convert_name.setText(f"1 {self.conversion.source_name or 'mV'} equals")
        if self.series.n:
            self.draw(time.time())
        self.fill_table()

    def ask_note(self):
        when = time.time()                       # the moment of the click, not of OK
        text, ok = QInputDialog.getText(self, "Add note", f"Note at {clock(when)}")
        if ok and text.strip():
            self.add_note(when, text.strip())

    def add_note(self, when, text):
        self.plot.add_note(when, text)
        self.log_event(when, "Note", text)
        if self.recorder:
            self.save(lambda: self.recorder.note(when, text))

    def save_image(self):
        name = self.folder / f"{self.name}-{dt.datetime.now():%Y%m%d-%H%M%S}.png"
        self.folder.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Save image", str(name), "Pictures (*.png)")
        if path:
            path = path if path.lower().endswith(".png") else path + ".png"
            ok = self.plot.grab().save(path)
            self.log_event(time.time(), "Image saved" if ok else "Image not saved", path, theme.TEXT if ok else theme.RED)

    # -- recording ---------------------------------------------------------
    def save(self, write):
        """Run a write; if the disk refuses, stop and say so instead of losing data quietly."""
        try:
            write()
        except OSError as error:
            path = self.recorder.path
            self.recorder = None
            self.rec_button.setText("Start recording")
            self.log_event(time.time(), "Recording stopped", f"Could not write {path}: {error.strerror}", theme.RED)

    def toggle_recording(self):
        if self.recorder:
            self.stop_recording("Stopped by you")
        elif self.start_recording(self.name):
            self.set_stop_time()

    def start_recording(self, name: str) -> bool:
        """Begin a file. False, with a line in Events, if it could not be made."""
        if self.converted.isChecked() and self.conversion.unit:
            conversion = Conversion(self.conversion.factor, self.conversion.unit,
                                    self.conversion.source_prefix, self.conversion.source_unit)
        else:
            conversion = None
        try:
            self.recorder = Recorder(self.folder, name, conversion)
        except OSError as error:
            self.log_event(time.time(), "Cannot record", f"{self.folder}: {error.strerror}", theme.RED)
            return False
        self.record_until = None
        self.rec_button.setText("Stop recording")
        self.log_event(time.time(), "Recording started", self.recorder.path.name)
        return True

    def set_stop_time(self):
        limit = self.stop_after.currentData()
        self.record_until = self.recorder.started.timestamp() + limit if self.recorder and limit else None

    def stop_recording(self, why):
        if self.recorder:
            done, self.recorder = self.recorder, None
            done.close()
            self.rec_button.setText("Start recording")
            self.rec_file.setText(f"{done.path.name}\n{done.count:,} readings saved")     # the name needs the whole line
            self.log_event(time.time(), "Recording saved", f"{done.path.name}, {done.count:,} readings. {why}.")
            self.recorded.emit(done.path)

    def show_recording(self, now):
        if self.recorder and self.record_until and now >= self.record_until:
            self.stop_recording(f"Stopped after {span_text(self.record_until - self.recorder.started.timestamp())}")
        if self.recorder:
            seconds = int(now - self.recorder.started.timestamp())
            self.rec_title.setText("Recording")
            self.rec_time.setText(f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}")
            self.rec_file.setText(f"{self.recorder.path.name}\n{self.recorder.count:,} readings saved")
        else:
            self.rec_title.setText("Not recording")
            self.rec_time.setText("")

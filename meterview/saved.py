"""The Saved log screen: the meter's own memory, downloaded or opened from a file."""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLineEdit,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from . import theme
from .data import number_text
from .link import Link
from .live import SHAPES
from .logfile import LogFile
from .measure import HOLE, Records, log_flags, log_summary, record_at
from .measuring import CursorPage
from .meters.base import MEASURES, PREFIX, LogRecord, Measure
from .panel import MOST, FlagTable, Lower, moment_text
from .plot import elapsed_text
from .widgets import choices, label, span_text

DOWNLOAD = "Download from meter"


def value_text(value: float, prefix: str, decimals: int) -> str:
    return "OL" if math.isnan(value) else number_text(value / PREFIX[prefix], decimals)


class SavedPage(CursorPage):
    NOUN = "record"

    def __init__(self, link: Link, folder: Path):
        super().__init__()
        self.setObjectName("page")
        self.link, self.folder = link, folder
        self.file: LogFile | None = None
        self.unsure = ""                         # what went wrong last, until something goes right
        self.index = 0                           # the record described under the plot
        self.held = False                        # a click keeps it there
        self.before_click = (0, False)
        self.wanted = None                       # what self.measured was measured for
        self._build()
        link.log_progress.connect(self.on_progress)
        link.log_ready.connect(self.on_log)
        link.log_failed.connect(self.on_failed)
        self.show_file()

    # -- layout ------------------------------------------------------------
    def _build(self):
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._side())
        main = QVBoxLayout()
        main.setContentsMargins(24, 18, 24, 18)
        main.setSpacing(12)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        tools.addLayout(choices(self, SHAPES, "Band", self.set_style))
        tools.addStretch()
        self.cursor_button = QPushButton("Cursors", checkable=True, toggled=lambda on: self.cursors.show(on))
        self.note_button = QPushButton("Add note", clicked=self.ask_note)
        self.export_button = QPushButton("Export CSV", clicked=self.export)
        self.image_button = QPushButton("Save image", clicked=self.save_image)
        for button in (self.cursor_button, self.note_button, self.export_button, self.image_button):
            tools.addWidget(button)
        main.addLayout(tools)
        self.make_plot()
        main.addWidget(self.make_cursor_row())
        self.plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)      # takes what is left
        self.plot.setAccessibleName("The meter's log over time")
        self.plot.moved.connect(self.draw)
        self.plot.view.fit.connect(self.on_double_click)
        self.plot.view.clicked.connect(self.on_click)
        self.plot.pointed.connect(self.on_point)
        self.line = pg.InfiniteLine(angle=90, pen=pg.mkPen(theme.TEXT, width=1.2, style=Qt.DashLine))
        self.line.setZValue(15)
        self.line.hide()
        self.plot.addItem(self.line)
        main.addWidget(self.plot, 1)
        under = QHBoxLayout()
        self.record_text = label("", "mono")
        self.hint = label("", "small")
        for item in (self.record_text, self.hint):
            item.setMinimumWidth(1)
        under.addWidget(self.record_text)
        under.addStretch()
        under.addWidget(self.hint)
        main.addLayout(under)
        inside = QWidget(objectName="page")
        below = QVBoxLayout(inside)
        below.setContentsMargins(0, 0, 0, 0)
        below.setSpacing(8)
        below.addWidget(self.make_measurements())
        below.addWidget(self._flagged())
        self.lower = Lower(inside)
        main.addWidget(self.lower)
        row.addLayout(main, 1)
        self.panel.moment = self.flag_table.list.moment = self.moment
        self.flag_table.list.most = MOST
        self.cursors.changed.connect(self.on_cursors)

    def _flagged(self):
        """The flagged stretches, there only while a rule is chosen."""
        self.flagged = QWidget()
        col = QVBoxLayout(self.flagged)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        top = QHBoxLayout()
        self.flag_title, self.flag_where = label("", "bold"), label("", "small")
        self.flag_where.setMinimumWidth(1)
        top.addWidget(self.flag_title)
        top.addStretch()
        top.addWidget(self.flag_where)
        col.addLayout(top)
        self.flag_table = FlagTable()
        self.flag_table.setFixedHeight(4 * 36)
        col.addWidget(self.flag_table)
        return self.flagged

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.lower.setMaximumHeight(max(Lower.LEAST, self.height() // 2))        # the plot comes first
        self.fit_cursor_row()
        self.hint.setVisible(self.width() >= 1400)          # or it would cut off the record beside it

    def _side(self):
        side = QWidget(objectName="side")
        side.setAttribute(Qt.WA_StyledBackground)
        col = QVBoxLayout(side)
        col.setContentsMargins(24, 22, 24, 22)
        col.setSpacing(8)
        self.get_button = QPushButton(DOWNLOAD, objectName="go", clicked=self.download)
        self.open_button = QPushButton("Open a saved file", clicked=self.ask_open)
        col.addWidget(self.get_button)
        col.addWidget(self.open_button)
        col.addSpacing(14)
        grid = QGridLayout()
        grid.setVerticalSpacing(8)
        self.count, self.start, self.end = (label("-", "mono") for _ in range(3))
        self.max, self.min = label("-", name="max"), label("-", name="min")
        for i, (name, value) in enumerate((("Records", self.count), ("Started", self.start), ("Ended", self.end),
                                           ("Maximum", self.max), ("Minimum", self.min))):
            grid.addWidget(label(name, "soft"), i, 0)
            grid.addWidget(value, i, 1, Qt.AlignRight)
        col.addLayout(grid)
        col.addSpacing(14)
        col.addWidget(label("Meter was measuring", "soft"))
        self.measuring = QComboBox(objectName="measuring")
        self.measuring.setAccessibleName("Meter was measuring")
        for m in MEASURES:
            self.measuring.addItem(m.name)
        self.measuring.activated.connect(self.on_choose)
        self.other = QLineEdit()
        self.other.setAccessibleName("Unit the meter was measuring in")
        self.other.setPlaceholderText("Type a unit")
        self.other.setMaxLength(12)
        self.other.editingFinished.connect(self.on_other)
        self.other.hide()
        col.addWidget(self.measuring)
        col.addWidget(self.other)
        col.addSpacing(6)
        self.trouble, self.message = label("", "trouble"), label("", "small")
        for item in (self.trouble, self.message):
            item.setWordWrap(True)
            item.setTextFormat(Qt.PlainText)
            item.setTextInteractionFlags(Qt.TextSelectableByMouse)
            col.addWidget(item)
        col.addStretch()
        col.addSpacing(14)
        col.addWidget(label("Clear memory on the meter", "bold"))
        help_text = label("This app only reads. Once your file looks right, turn the dial to VIEW MEM "
                          "and press the blue CLEAR MEM button.", "small")
        help_text.setWordWrap(True)
        col.addWidget(help_text)
        area = QScrollArea(widgetResizable=True, frameShape=QScrollArea.NoFrame)   # for short windows
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFixedWidth(306)
        area.setWidget(side)
        return area

    # -- getting a log -----------------------------------------------------
    def refresh(self):
        """Called often by the window, since the cable comes and goes."""
        ready = self.link.running and not self.link.downloading
        self.get_button.setEnabled(ready)
        self.get_button.setToolTip("" if self.link.running else "Connect to the meter first")
        if not self.link.downloading:
            self.get_button.setText(DOWNLOAD)

    def download(self):
        self.link.download()
        self.say("")
        self.get_button.setText("Downloading")
        self.refresh()

    def on_progress(self, percent: int):
        self.get_button.setText(f"Downloading, {percent}%")

    def on_failed(self, why: str):
        self.say(why)
        self.refresh()

    def on_log(self, raw: bytes, clock_zero):
        self.refresh()
        try:
            made = LogFile.save(self.folder, self.link.meter.name.lower().replace(" ", ""), raw, clock_zero)
        except ValueError as error:
            self.say(str(error))
        except OSError as error:
            self.say(f"Could not save the log in {self.folder}: {error.strerror}. It is still in the meter.")
        else:
            self.show_file(made)

    def ask_open(self):
        folder = self.file.path.parent if self.file else self.folder
        path, _ = QFileDialog.getOpenFileName(self, "Open a saved log", str(folder), "Meter logs (*.bin);;All files (*)")
        if path:
            self.open(Path(path))

    def open(self, path: Path):
        try:
            made = LogFile.open(path)
        except ValueError as error:
            self.say(f"{path.name}: {error}")
        except OSError as error:
            self.say(f"Could not open {path.name}: {error.strerror}")
        else:
            self.show_file(made)

    # -- showing it --------------------------------------------------------
    def say(self, trouble: str):
        self.unsure = trouble
        self.show_messages()

    def show_file(self, file: LogFile | None = None):
        """Show a newly opened log, or the empty screen."""
        same = bool(file and self.file and file.measure and file.measure == self.file.measure)
        self.file, self.unsure, self.held = file, "", False
        self.measured = self.wanted = None
        for button in (self.note_button, self.export_button, self.image_button):
            button.setEnabled(file is not None)
        self.plot.clear_marks()
        self.line.setVisible(file is not None)
        for axis in (self.plot.values, self.plot.times):   # no numbers on an empty plot
            axis.setStyle(showValues=file is not None)
        self.measuring.setPlaceholderText("Choose" if file else "-")
        self.measuring.setEnabled(bool(file and file.log.measure is None))
        self.other.hide()
        self.other.clear()
        if file:
            r = file.log.records
            self.origin = file.started if file.started is not None else 0.0      # where the plot's time begins
            self.starts = np.array([file.since_start(x.start) for x in r]) + self.origin
            self.ends = np.array([file.since_start(x.end) for x in r]) + self.origin
            self.lows, self.averages, self.highs = (np.array([getattr(x, name) for x in r])
                                                    for name in ("low", "average", "high"))
            self.records = Records(self.starts, self.ends, self.lows, self.averages, self.highs,
                                   np.array([x.samples for x in r], dtype=float))
            sizes = np.nan_to_num(np.fmax(np.abs(self.lows), np.abs(self.highs)), nan=-1.0)
            self.prefix = r[int(np.argmax(sizes))].prefix          # the axis uses the largest reading's
            self.ranges = self._ranges(r)
            self.cursors.recorded = self.starts[0], self.ends.max()
            self.plot.show_elapsed(file.started is None)
            for at, text in file.notes:
                self.plot.add_note(self.origin + at, text)
            peaks = np.nan_to_num(self.highs, nan=-np.inf)
            self.index = int(np.argmax(peaks))
            self.show_choice()
            self.cursors.clear(("X1", "X2"))     # moments of another log
            if not same:
                self.cursors.forget_levels()
            self.fit()
        else:
            self.measuring.setCurrentIndex(-1)
        self.show_details()
        self.show_messages()
        self.show_cursors()

    @staticmethod
    def _ranges(records) -> list[tuple]:
        """(largest value, prefix, decimals) of every range the meter used, smallest first."""
        largest = {}
        for r in records:
            size = np.fmax(abs(r.low), abs(r.high))
            largest[r.prefix, r.decimals] = float(np.fmax(size, largest.get((r.prefix, r.decimals), 0.0)))
        return sorted((size, prefix, decimals) for (prefix, decimals), size in largest.items())

    def show_choice(self):
        m = self.file.measure
        self.measuring.setCurrentIndex(self.measuring.findText(m.name) if m else -1)
        if m and m.name == "Other":
            self.other.setText(m.unit)
            self.other.show()

    def unit(self, prefix: str) -> str:
        """The unit with its prefix, such as mV. A question mark when it is not known."""
        m = self.file.measure
        if m and m.name != "Other":
            return prefix + m.unit.split(" ")[0]           # V, not V DC
        return prefix + (m.unit if m else "?")

    def show_details(self):
        """Everything in words and numbers: the side panel and the line under the plot."""
        if not self.file:
            for item in (self.count, self.start, self.end, self.max, self.min):
                item.setText("-")
            self.record_text.setText("")
            self.hint.setText("")
            return
        log, short = self.file.log, self.file.length < 600
        self.count.setText(f"{len(log.records)} of {log.capacity}" if log.capacity else str(len(log.records)))
        if self.file.started is None:
            self.start.setText("Not known")
            self.end.setText(f"{span_text(self.file.length)} later")
        else:
            for item, t in ((self.start, self.starts[0]), (self.end, self.ends.max())):
                day = dt.datetime.fromtimestamp(t)
                item.setText(f"{day:%b} {day.day}, {day:{'%H:%M:%S' if short else '%H:%M'}}")
        for item, values, pick in ((self.max, self.highs, np.nanargmax), (self.min, self.lows, np.nanargmin)):
            if np.isnan(values).all():
                item.setText("OL")
            else:
                r = log.records[int(pick(values))]
                item.setText(self.with_unit(float(np.nanmax(values) if pick is np.nanargmax else np.nanmin(values)), r))
        m = self.file.measure
        name = self.prefix + m.unit if m else f"{self.prefix}?  (unit not known)"
        self.plot.set_unit(name, PREFIX[self.prefix])
        self.show_record()
        self.show_levels()
        self.show_measured()

    def with_unit(self, value: float, r: LogRecord) -> str:
        return f"{value_text(value, r.prefix, r.decimals)} {self.unit(r.prefix)}"

    def clock(self, i: int) -> str:
        if self.file.started is None:
            return elapsed_text(self.starts[i], 0.1 if self.file.length < 600 else 1)
        return f"{dt.datetime.fromtimestamp(self.starts[i]):{'%H:%M:%S' if self.file.length < 600 else '%H:%M'}}"

    def show_record(self):
        r = self.file.log.records[self.index]
        low, average, high = (value_text(v, r.prefix, r.decimals) for v in (r.low, r.average, r.high))
        self.record_text.setText("   ".join((
            f"Record {self.index + 1}", self.clock(self.index), f"Min {low}", f"Avg {average}",
            f"Max {high} {self.unit(r.prefix)}", f"{r.samples:,} reading{'' if r.samples == 1 else 's'}")))
        self.line.setValue(self.middle(self.index))
        self.show_hint()

    def show_hint(self):
        """A click moves the selected cursor, if there is one. Otherwise it holds a record."""
        if not self.file:
            self.hint.setText("")
        elif self.moving:
            self.hint.setText("Held on this record" if self.held else "Point at the plot to read any record")
        else:
            self.hint.setText("Held on this record. Click again to let go" if self.held
                              else "Point at the plot to read any record, click to hold it")

    def show_messages(self):
        file, said = self.file, []
        if self.link.downloading:
            said.append("Live reading is paused until the download ends.")
        if not file:
            if not self.unsure and not self.link.downloading:
                said.append("Download the meter's log, or open a saved .bin file.")
        else:
            code = f"0x{file.log.code:02x}"
            if file.log.measure is None:
                said.append(f"The log's code {code} is not known. You chose the unit, for this file only." if file.measure
                            else f"The log's code {code} is not known. Choose what the meter was measuring.")
            if file.started is None:
                said.append("No clock times with this file, so the plot shows time from the start.")
            said.append(file.path.name)
        trouble = [self.unsure] if self.unsure else []
        if file and not file.log.complete:
            trouble.append(f"This log is cut short: {len(file.log.records)} of {file.log.expected} records are here. "
                           "If it is still in the meter, download it again.")
        if file and file.foreign_csv:
            trouble.append(f"{file.csv_path.name} does not match this log, so it is not used or changed.")
        self.trouble.setText("\n\n".join(trouble))
        self.trouble.setVisible(bool(trouble))
        self.message.setText("\n\n".join(said))

    # -- the plot ----------------------------------------------------------
    def fit(self):
        if self.file:
            self.draw(self.starts[0], max(self.ends.max(), self.starts[0] + 0.1))

    def draw(self, start=None, end=None):
        """Each record is a flat step from its start to its end."""
        if not self.file:
            return
        if start is None:
            start, end = self.plot.view.viewRange()[0]
        seen = np.flatnonzero((self.ends >= start) & (self.starts <= end))
        s, e = self.starts[seen], self.ends[seen]
        holes = 2 * (np.flatnonzero(s[1:] - e[:-1] > HOLE) + 1)
        pairs = [np.column_stack([a, b]).ravel() for a, b in
                 ((s, e), *((v[seen], v[seen]) for v in (self.lows, self.averages, self.highs)))]
        # while a level is dragged the axis holds still, or it would run away from the mouse
        still = self.cursors.dragging in ("Y1", "Y2")
        self.plot.draw([np.insert(q, holes, np.nan) for q in pairs], start, end, still, self.cursors.levels)
        self.plot.draw_gaps(self.blanks(), start, end)
        self.measure()

    def set_style(self, shape: str):
        self.plot.shape = shape
        self.draw()

    def blanks(self) -> list:
        """Overloads and missing stretches, which the plot leaves blank and labels."""
        found = []
        for i in range(len(self.starts)):
            if i and self.starts[i] - self.ends[i - 1] > HOLE:
                found.append([self.ends[i - 1], self.starts[i], "No record"])
            if math.isnan(self.lows[i]) or math.isnan(self.highs[i]):
                if found and found[-1][2] == "Overload" and self.starts[i] - found[-1][1] <= HOLE:
                    found[-1][1] = self.ends[i]
                else:
                    found.append([self.starts[i], self.ends[i], "Overload"])
        return [(a, b, f"{what}, {span_text(b - a)}") for a, b, what in found]

    def middle(self, i: int) -> float:
        return float(self.starts[i] + self.ends[i]) / 2

    def on_point(self, when: float):
        if self.file and not self.held:
            away = np.maximum(np.maximum(self.starts - when, when - self.ends), 0)
            self.index = int(np.argmin(away))
            self.show_record()

    def on_click(self, when: float):
        if self.file:
            self.before_click = (self.index, self.held)
            if not self.moving:
                self.held = not self.held
                self.show_record()

    def on_double_click(self):
        if self.file:
            self.index, self.held = self.before_click      # its first click was not meant to hold
            self.show_record()
            self.fit()

    # -- cursors: what CursorPage asks for ---------------------------------
    @property
    def filled(self) -> bool:
        return self.file is not None

    @property
    def moving(self) -> bool:
        """Does a click move a cursor?"""
        return self.cursors.value(self.cursors.selected) is not None if self.cursors.selected else False

    def snap_time(self, when: float, past: float | None) -> float:
        i, middle = record_at(self.records, when), self.records.middle
        if i is None:                            # where the log has no record: exactly there
            return when
        up = past is not None and when > past
        if past is not None and (middle[i] <= past if up else middle[i] >= past):
            i = min(max(i + (1 if up else -1), 0), len(middle) - 1)
        return float(middle[i])

    def at_cursor(self, name: str):
        when = self.cursors.value(name)
        if when is None:
            return None
        i = record_at(self.records, when)
        return when, None if i is None else float(self.averages[i])

    def moment(self, t: float, brief=False) -> str:
        return elapsed_text(t, 0.1) if self.file.started is None else moment_text(t, brief)

    def text(self, value: float) -> str:
        """As the meter would show it: in the smallest range it used in this log that has room for it."""
        if math.isnan(value):
            return "-"
        size, prefix, decimals = next((r for r in self.ranges if r[0] >= abs(value) * (1 - 1e-9)), self.ranges[-1])
        return f"{value_text(value, prefix, decimals)} {self.unit(prefix)}"

    def digits(self) -> int:
        """Of the finest range in the log, in the axis's unit."""
        finest = max(d - math.log10(PREFIX[p]) for _, p, d in self.ranges)
        return max(0, min(9, round(finest + math.log10(PREFIX[self.prefix]))))

    def unit_name(self) -> str:
        return self.unit(self.prefix) if self.file else ""

    def plot_scale(self) -> float:
        return PREFIX[self.prefix]

    def on_cursors(self):
        self.show_cursors()
        self.show_hint()
        if not self.cursors.dragging:            # fits the axis to the levels
            self.draw()
        self.measure()

    def on_rule(self, on: bool):
        self.flagged.setVisible(on)
        self.lower.setVisible(self.cursors.shown)

    def measure(self):
        """A log has 995 records at the most, so this never needs the background."""
        if not (self.file and self.cursors.shown):
            self.shade.show_flags(None)
            return
        between, start, end = self.asked_range()
        rule, levels = self.ready_rule()
        wanted = between, start, end, rule, *levels
        if wanted != self.wanted:
            self.wanted = wanted
            self.measured = (between, rule, log_summary(self.records, start, end),
                             log_flags(self.records, start, end, rule, *levels) if rule else None)
        self.show_measured()

    def show_list(self, title, where, found, rule, message):
        self.flag_title.setText(title)
        self.flag_where.setText(where)
        self.flag_table.show_flags(found, rule, message, self.text)

    # -- what the person adds ----------------------------------------------
    def keep(self, change) -> bool:
        """Run something that saves the CSV, and say so if it could not."""
        try:
            change()
        except OSError as error:
            self.say(f"Not saved in {self.file.csv_path.name}: {error.strerror}. Nothing was changed.")
            return False
        self.say("")
        return True

    def ask_note(self):
        if not self.held:
            self.say("Turn Cursors off and click a record in the plot first. The note goes there." if self.moving
                     else "Click a record in the plot first. The note goes there.")
            return
        text, ok = QInputDialog.getText(self, "Add note", f"Note on record {self.index + 1}, {self.clock(self.index)}")
        if ok and text.strip():
            self.add_note(text.strip())

    def add_note(self, text: str):
        when = self.middle(self.index)
        if self.keep(lambda: self.file.add_note(when - self.origin, text)):
            self.plot.add_note(when, text)
            self.held = False
            self.show_record()

    def on_choose(self, row: int):
        m = MEASURES[row]
        self.other.setVisible(m.name == "Other")
        if m.name == "Other":                    # wait for the unit
            self.other.setFocus()
        else:
            self.choose(m)

    def on_other(self):
        unit = self.other.text().strip()
        if self.file and unit and self.other.isVisibleTo(self):
            self.choose(Measure("Other", unit))

    def finish(self):
        """The window is closing: keep a unit still being typed, then listen no more."""
        self.on_other()
        self.other.blockSignals(True)

    def choose(self, m: Measure):
        if m == self.file.measure:
            return
        if not self.keep(lambda: self.file.choose(m)):
            self.other.hide()
            self.show_choice()
        self.show_details()
        self.show_messages()

    # -- files to take away ------------------------------------------------
    def ask_save(self, title: str, ending: str, kinds: str) -> Path | None:
        """Ask where to save. The dialog itself asks before replacing a file."""
        dialog = QFileDialog(self, title, str(self.file.path.parent), kinds)
        dialog.setAcceptMode(QFileDialog.AcceptSave)
        dialog.setDefaultSuffix(Path(ending).suffix[1:])
        dialog.selectFile(self.file.path.stem + ending)
        return Path(dialog.selectedFiles()[0]) if dialog.exec() else None

    def export(self):
        if path := self.ask_save("Export CSV", "-export.csv", "CSV files (*.csv)"):
            self.export_to(path)

    def export_to(self, path: Path):
        if path.suffix.lower() == ".bin":        # never write over a raw log
            path = path.with_name(path.name + ".csv")
        try:
            self.file.write_csv(path)
            self.say("")
        except OSError as error:
            self.say(f"Could not write {path.name}: {error.strerror}")

    def save_image(self):
        if path := self.ask_save("Save image", ".png", "Pictures (*.png)"):
            self.say("" if self.plot.grab().save(str(path), "PNG") else f"Could not write {path.name}")

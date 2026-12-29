"""What the screens with cursors share: the cursor row, the typed levels, and filling in the measurements.

docs/cursors.md has the rules. cursors.py draws the lines, panel.py the columns and the list.
"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from . import cursors, theme
from .cursors import Cursors
from .data import number_text
from .measure import OUTSIDE
from .panel import NEEDS, RULE_NAMES, RULES, Panel, lacking
from .plot import Shade, TrendPlot
from .widgets import Toolbar, combo, label, restyle

WORDS = {"V": "volts", "A": "amps", "Ω": "ohms", "Hz": "hertz"}
TYPING = 600              # milliseconds without a key before a typed level is used


class CursorButton(QPushButton):
    """Turns one cursor on or off. While it is on, the arrow keys move it from here too."""

    def __init__(self, name: str, lines: Cursors):
        super().__init__(name, checkable=True)
        self.name, self.lines = name, lines
        self.setProperty("role", "time" if name[0] == "X" else "level")
        self.setAccessibleName(f"{name} {'time' if name[0] == 'X' else 'level'} cursor")
        self.clicked.connect(lambda on: lines.turn(name, on))

    def keyPressEvent(self, event):
        if cursors.way(event) and self.isChecked():
            self.lines.select(self.name)
            self.lines.nudge(cursors.way(event))
        else:
            super().keyPressEvent(event)


class CursorPage(QWidget):
    """A screen with a trend plot and cursors on it. Each screen says what its data is, below."""

    NOUN = "reading"
    measured = None                              # what was last measured, ending in: between, rule, Summary, Flags

    # -- what each screen has to say ---------------------------------------
    @property
    def filled(self) -> bool:
        """Is there anything to measure?"""
        raise NotImplementedError

    def snap_time(self, when: float, past: float | None) -> float:
        """The nearest moment an X cursor may rest on. With `past`, it has to be beyond it."""
        raise NotImplementedError

    def at_cursor(self, name: str):
        """The time and the value at an X cursor: None if it is off, and no value where nothing was recorded."""
        raise NotImplementedError

    def measure(self):
        """Fill self.measured if anything changed, and show it."""
        raise NotImplementedError

    def on_cursors(self):
        """A cursor was moved, turned on or off, or selected."""
        raise NotImplementedError

    def on_rule(self, on: bool):
        """A flag rule was chosen or left, or the cursors were shown or hidden."""
        raise NotImplementedError

    def show_list(self, title: str, where: str, found, rule, message: str):
        """Show the flagged stretches. There may be none, with a message to say why."""
        raise NotImplementedError

    def text(self, value: float) -> str:
        """A value and its unit, as the display would show it."""
        raise NotImplementedError

    def digits(self) -> int:
        """Digits after the point for a level."""
        raise NotImplementedError

    def unit_name(self) -> str:
        """The unit on the plot's axis."""
        raise NotImplementedError

    def plot_scale(self) -> float:
        """Base units for each unit on the plot's axis."""
        raise NotImplementedError

    # -- layout ------------------------------------------------------------
    def make_plot(self) -> TrendPlot:
        self.plot = TrendPlot()
        self.plot.setMinimumHeight(240)
        self.cursors = Cursors(self.plot, self.snap)
        self.shade = Shade(theme.LEVEL)
        self.plot.addItem(self.shade, ignoreBounds=True)
        return self.plot

    def make_cursor_row(self) -> Toolbar:
        self.cursor_row = Toolbar()
        self.cursor_buttons, self.row_words = {}, []           # the words are left out in a narrow window
        row = QHBoxLayout()
        row.setSpacing(4)
        for title, role, names in (("Time", "time", ("X1", "X2")), ("Level", "level", ("Y1", "Y2"))):
            self.row_words.append(label(title, role))
            self.row_words[-1].setContentsMargins(0, 0, 6, 0)
            row.addWidget(self.row_words[-1])
            for name in names:
                self.cursor_buttons[name] = CursorButton(name, self.cursors)
                row.addWidget(self.cursor_buttons[name])
            row.addSpacing(18)
        more = QHBoxLayout()
        self.flag_word = label(f"Flag {self.NOUN}s", "soft")
        more.addWidget(self.flag_word)
        self.flag_rule = combo(RULES, None, self.set_rule, f"Flag {self.NOUN}s")
        self.flag_rule.setToolTip(f"Flag {self.NOUN}s")
        more.addWidget(self.flag_rule)
        more.addWidget(QPushButton("Clear", clicked=self.clear_cursors))
        more.addStretch()
        self.cursor_hint = label("", "small")
        self.cursor_hint.setMinimumWidth(1)
        more.addWidget(self.cursor_hint)
        self.cursor_row.row.addLayout(row)
        self.cursor_row.row.addLayout(more, 1)
        return self.cursor_row

    def make_measurements(self) -> QWidget:
        self.measurements = QWidget()
        col = QVBoxLayout(self.measurements)
        col.setContentsMargins(0, 0, 0, 0)
        self.panel = Panel(self.NOUN)
        col.addWidget(self.panel)
        line = QFrame(objectName="rule")
        line.setFixedHeight(1)
        col.addWidget(line)
        self.level_boxes = self.panel.boxes
        for name, box in self.level_boxes.items():
            wait = QTimer(box, singleShot=True, interval=TYPING, timeout=lambda n=name: self.type_level(n))
            box.textEdited.connect(lambda _, w=wait: w.start())
            box.editingFinished.connect(lambda n=name, w=wait: (w.stop(), self.type_level(n)))
        return self.measurements

    def fit_cursor_row(self):
        """Leave out words the window has no room for."""
        room = self.width() - 306 - 48           # beside the numbers, inside the margins
        for item in self.row_words:
            item.setVisible(room >= 720)
        self.flag_word.setText(f"Flag {self.NOUN}s" if room >= 720 else "Flag")
        self.cursor_hint.setVisible(room >= 1040)
        self.cursor_row.arrange()

    # -- cursors -----------------------------------------------------------
    def snap(self, name: str, value: float, past: float | None) -> float:
        """The nearest place a cursor may rest: on a reading, or on a level the display can show.

        With `past`, the place has to be beyond it, so an arrow key always moves something.
        """
        if name[0] == "X":
            return self.snap_time(value, past)
        step = self.plot_scale() * 10 ** -self.digits()
        count = round(value / step)
        if past is not None:
            before = round(past / step)
            count = max(count, before + 1) if value > past else min(count, before - 1)
        if self.plot.log:
            count = max(count, 1)                # a log axis has no zero
        return float(f"{count * step:.12g}")

    def clear_cursors(self):
        for box in self.level_boxes.values():    # also what was typed and marked wrong
            self.mark(box, False)
        self.cursors.clear()
        self.show_levels()

    def show_cursors(self):
        """The row and the boxes, as the cursors are now."""
        lines = self.cursors
        self.cursor_row.setVisible(lines.shown)
        self.measurements.setVisible(lines.shown)
        for name, button in self.cursor_buttons.items():
            button.setChecked(lines.on[name])
        self.cursor_hint.setText(f"Drag a line, or click the plot to move {lines.selected}" if lines.selected
                                 else "Turn on a cursor to measure")
        self.plot.view.setCursor(Qt.CrossCursor if lines.shown and lines.selected else Qt.ArrowCursor)
        self.show_levels(moved=True)
        self.show_rule()

    def level_text(self, value: float) -> str:
        """A level as the display would show it, with up to 2 more digits if it was typed with more."""
        exact = value / self.plot_scale()
        digits = next((d for d in range(self.digits(), self.digits() + 2)
                       if abs(round(exact, d) - exact) <= 1e-9 * abs(exact)), self.digits() + 2)
        return number_text(exact, digits)

    def show_levels(self, moved=False):
        """Keep the boxes up to date, but never write over what is being typed or is marked wrong."""
        for button in self.cursor_buttons.values():
            button.setEnabled(self.filled)
        self.flag_rule.setEnabled(self.filled)
        unit = self.unit_name().split(" ")[0]
        for name, box in self.level_boxes.items():
            self.panel.names[name].setText(f"{name}, {WORDS.get(unit, unit)}" if unit else name)
            box.setEnabled(self.filled)
            value = self.cursors.value(name)
            text = "" if value is None else self.level_text(value)
            if moved and value != box.property("level") or not (box.hasFocus() or box.property("bad")):
                box.setProperty("level", value)
                self.mark(box, False)
                if box.text() != text:
                    box.setText(text)

    @staticmethod
    def mark(box, bad: bool):
        if bool(box.property("bad")) != bad:
            box.setProperty("bad", bad)
            restyle(box)

    def type_level(self, name: str):
        """Use what was typed. An empty box turns its cursor off; anything but a number is marked."""
        if not self.cursors.shown:               # a box also loses the keyboard when it is hidden
            return
        box = self.level_boxes[name]
        text, value = box.text().strip().replace(",", ".").replace("−", "-"), self.cursors.value(name)
        if text == ("" if value is None else self.level_text(value).replace("−", "-")):
            self.mark(box, False)                # as it was
            return
        try:
            typed = float(text) if text else None
        except ValueError:
            typed = math.nan
        good = typed is None or abs(typed) < 1e9
        self.mark(box, not good)
        if good:
            level = None if typed is None else typed * self.plot_scale()
            box.setProperty("level", level)      # so the text stays as it is being typed
            if typed is None:
                self.cursors.turn(name, False)
            else:
                self.cursors.put(name, level)

    # -- measurements ------------------------------------------------------
    def set_rule(self, rule):
        """Flag readings, turning on the levels the rule needs."""
        for name in NEEDS[rule]:
            if self.cursors.value(name) is None:
                self.cursors.turn(name, True)
        self.show_rule()
        self.measure()

    def show_rule(self):
        self.on_rule(bool(self.cursors.shown and self.flag_rule.currentData()))

    def asked_range(self) -> tuple[bool, float, float]:
        """What to measure: from X1 to X2 when both are on, otherwise the time shown."""
        x1, x2 = self.cursors.value("X1"), self.cursors.value("X2")
        if None in (x1, x2):
            return (False, *map(float, self.plot.view.viewRange()[0]))
        return (True, *sorted((x1, x2)))

    def ready_rule(self) -> tuple:
        """The rule and its levels, or None and no levels while something is missing."""
        rule, y1, y2 = self.flag_rule.currentData(), self.cursors.value("Y1"), self.cursors.value("Y2")
        if not rule or lacking(rule, y1, y2):
            return None, ()
        return rule, (y1, y2)[:len(NEEDS[rule])]

    def show_measured(self):
        if not self.cursors.shown:
            return
        between, rule, got, found = self.measured[-4:] if self.measured else (False, None, None, None)
        chosen, y1, y2 = self.flag_rule.currentData(), self.cursors.value("Y1"), self.cursors.value("Y2")
        lacks = lacking(chosen, y1, y2)
        if rule != chosen or lacks:              # those stretches belong to another rule
            found = None
        self.panel.show_time([self.at_cursor(name) for name in ("X1", "X2")], self.text)
        self.panel.show_readings(got, between, bool(chosen), self.text)
        self.panel.show_level(y1, y2, chosen, found, self.text)
        self.shade.show_flags(found)
        if not chosen:
            return
        where = "Between X1 and X2" if between else "Over the time shown"
        if chosen == OUTSIDE and found:
            where = f"{sum(found.side > 0):,} above, {sum(found.side < 0):,} below. {where}"
        self.show_list(RULE_NAMES[chosen] + (f" ({len(found):,})" if found is not None else ""), where, found, chosen,
                       lacks or ("Measuring" if found is None else f"No {self.NOUN} matches in this range"))

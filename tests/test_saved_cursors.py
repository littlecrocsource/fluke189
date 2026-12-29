"""The cursors, measurements and flags on Saved log, with real mouse and key events."""
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from meterview import measuring  # noqa: E402
from meterview.link import Link  # noqa: E402
from meterview.logfile import LogFile  # noqa: E402
from meterview.measure import ABOVE, BELOW, BETWEEN, OUTSIDE  # noqa: E402
from meterview.meters.base import MEASURES, Log, LogRecord  # noqa: E402
from meterview.saved import SavedPage  # noqa: E402
from test_cursors import click, drag, pixel, type_in  # noqa: E402
from test_measure import sample_values  # noqa: E402

DATA = Path(__file__).parent / "data"
START = 1798000000.0
MEASURE = {m.name: m for m in MEASURES}


@pytest.fixture
def page(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QApplication, "doubleClickInterval", staticmethod(lambda: 60))
    monkeypatch.setattr(measuring, "TYPING", 60)
    made = SavedPage(Link(), tmp_path)
    made.resize(1400, 900)
    made.show()
    made.activateWindow()
    assert QTest.qWaitForWindowActive(made)
    made.cursor_button.setChecked(True)
    app.processEvents()
    yield made
    made.close()


def show(page, rows, length=5.0, prefix="", decimals=3, kind="Volts DC", started=START):
    """Open a log made of (low, average, high) records."""
    made = tuple(LogRecord(i * length, (i + 1) * length, *map(float, r), 100, prefix, decimals, 5) for i, r in enumerate(rows))
    page.show_file(LogFile(page.folder / "made.bin", Log(made, len(made), True, 0, MEASURE[kind], 995), started))
    QApplication.processEvents()


@pytest.fixture
def sample(page):
    """The sample recording in docs/cursors.md, as a log of 5 s records."""
    show(page, [(r.min(), r.mean(), r.max()) for r in sample_values().reshape(-1, 20)])
    return page


def spot(page, when, level=None) -> QPoint:
    """A place on the plot, in the pixels the mouse uses."""
    low, high = page.plot.view.viewRange()[1]
    at = QPointF(START + when, (low + high) / 2 if level is None else level)
    return page.plot.mapFromScene(page.plot.view.mapViewToScene(at))


def turn_on(page, *names):
    for name in names:
        page.cursor_buttons[name].click()
    return page.cursors


def shown(page):
    return {key: value.text().replace("\u00a0", " ") for key, value in page.panel.values.items()}


def listed(page):
    model = page.flag_table.list
    return [tuple(model.data(model.index(r, c)) for c in range(3)) for r in range(model.rowCount())]


def pick(page, rule):
    page.flag_rule.setCurrentIndex(page.flag_rule.findData(rule))


# -- the row and the lines ---------------------------------------------------
def test_nothing_to_measure_without_a_log(page):
    assert not any(b.isEnabled() for b in page.cursor_buttons.values()) and not page.flag_rule.isEnabled()
    assert not any(shown(page).values())


def test_the_cursors_button_shows_and_hides_it_all(sample):
    turn_on(sample, "X1", "Y1")
    pick(sample, ABOVE)
    parts = sample.cursor_row, sample.lower, sample.measurements, sample.flagged
    assert all(part.isVisible() for part in parts)
    pick(sample, None)
    assert not sample.flagged.isVisible()
    tall = sample.plot.height()
    sample.cursor_button.setChecked(False)
    QApplication.processEvents()
    assert not any(part.isVisible() for part in parts) and sample.shade.found is None
    assert not sample.cursors.lines["X1"].isVisible() and sample.plot.height() > tall


def test_drag_rests_on_the_middle_of_a_record(sample):
    lines = turn_on(sample, "X1")
    drag(sample, spot(sample, lines.at["X1"] - START), spot(sample, 301))
    assert lines.at["X1"] == sample.middle(60) and not sample.held


def test_click_moves_the_cursor_and_holds_no_record(sample):
    lines = turn_on(sample, "X1")
    click(sample, spot(sample, 401))
    assert lines.at["X1"] == sample.middle(80) and not sample.held
    assert sample.index == 80                              # the line under the plot still follows the mouse
    turn_on(sample, "Y1")
    click(sample, spot(sample, 201, 12.65))                # clear of both lines: a click on one selects it
    assert abs(lines.at["Y1"] - 12.65) <= pixel(sample, 1) and lines.at["X1"] == sample.middle(80)
    turn_on(sample, "X1", "Y1")                            # both off: a click holds again
    click(sample, spot(sample, 101))
    assert sample.held and sample.index == 20


def test_a_held_record_stays_held(sample):
    sample.cursor_button.setChecked(False)
    click(sample, spot(sample, 101))
    sample.cursor_button.setChecked(True)
    lines = turn_on(sample, "X1")
    click(sample, spot(sample, 401))
    assert sample.held and sample.index == 20 and lines.at["X1"] == sample.middle(80)


def test_a_note_says_how_when_a_click_moves_a_cursor(sample):
    turn_on(sample, "X1")
    sample.ask_note()
    assert "Turn Cursors off" in sample.trouble.text()


def test_a_double_click_moves_nothing_and_shows_the_whole_log(sample):
    lines = turn_on(sample, "X1")
    before = lines.at["X1"]
    sample.draw(START + 100, START + 300)
    mouse, at = sample.plot.viewport(), spot(sample, 260)
    QTest.mouseClick(mouse, Qt.LeftButton, pos=at)
    QTest.mouseDClick(mouse, Qt.LeftButton, pos=at)
    QTest.qWait(100)
    assert lines.at["X1"] == before and not sample.held
    assert sample.plot.view.viewRange()[0] == pytest.approx([START, START + 600])


def test_arrow_keys_go_to_the_next_record(sample):
    lines = turn_on(sample, "X1")
    lines.put("X1", sample.middle(50))
    sample.plot.setFocus()
    QTest.keyClick(sample.plot, Qt.Key_Right)
    assert lines.at["X1"] == sample.middle(51)
    QTest.keyClick(sample.plot, Qt.Key_Left)
    QTest.keyClick(sample.plot, Qt.Key_Left)
    assert lines.at["X1"] == sample.middle(49)


def test_typed_levels_and_a_wrong_one(sample):
    type_in(sample, "Y1", "12,5")
    assert sample.cursors.value("Y1") == 12.5
    type_in(sample, "Y1", "12.5x")
    assert sample.level_boxes["Y1"].property("bad") and sample.cursors.value("Y1") == 12.5


def test_a_level_outside_the_log_stays_in_view(sample):
    type_in(sample, "Y1", "13.5")
    low, high = sample.plot.view.viewRange()[1]
    assert low < 12.4 and high > 13.5


# -- the numbers -------------------------------------------------------------
def test_the_sample_between_x1_and_x2(sample):
    sample.cursors.put("X1", sample.middle(30)), sample.cursors.put("X2", sample.middle(103))
    sample.cursors.put("Y1", 12.5)
    pick(sample, ABOVE)
    got = shown(sample)
    assert got["X1"].startswith("Avg 12.421 V at") and got["X2"].startswith("Avg 12.421 V at")
    assert (got["between"], got["frequency"]) == ("6 min 05 s", "2.74 mHz")
    assert (got["high"], got["average"], got["low"], got["peak"]) == ("12.712 V", "12.467 V", "12.416 V", "0.296 V")
    assert (got["period"], got["repeats"]) == ("2 min 00 s", "8.33 mHz")
    assert got["flagged"] == "4×, up to 1 min 50 s, 30%"
    assert sample.panel.readings.heading.text() == "Records between X1 and X2"
    assert sample.flag_title.text() == "Above Y1 (4)" and sample.flag_where.text() == "Between X1 and X2"
    rows = listed(sample)
    assert [row[1:] for row in rows] == [("up to 5.00 s", "12.712 V")] + [("up to 35.0 s", "12.586 V")] * 3
    assert len(sample.shade.found) == 4


def test_the_time_shown_without_x_cursors(sample):
    assert sample.panel.readings.heading.text() == "All records shown"
    sample.draw(START + 60, START + 160)     # zoomed to a part without the spike
    assert shown(sample)["high"] == "12.586 V"


@pytest.mark.parametrize("rule, title", [(OUTSIDE, "Outside Y1 and Y2 (2)"), (BETWEEN, "Between Y1 and Y2 (1)"), (BELOW, "Below Y1 (1)")])
def test_one_record_over_and_under(page, rule, title):
    show(page, [(5, 5, 5), (0, 5, 10), (5, 5, 5)])
    page.cursors.put("Y1", 4.0)
    page.cursors.put("Y2", 6.0)
    pick(page, rule)
    assert page.flag_title.text() == title
    if rule == OUTSIDE:
        assert page.flag_where.text() == "1 above, 1 below. Over the time shown"
        assert shown(page)["flagged"] == "2×, up to 5.00 s, 33%"         # its time is counted once


def test_overloads_and_no_times(page):
    shutil.copy(DATA / "log-ohms-2-records.bin", page.folder)
    page.open(page.folder / "log-ohms-2-records.bin")
    page.cursors.put("X1", page.middle(0)), page.cursors.put("X2", page.middle(1))
    pick(page, ABOVE)
    got = shown(page)
    assert (got["X1"], got["X2"]) == ("Avg 150.09 Ω at 0:00:16.7", "OL at 0:00:44.6")
    assert got["change"] == "Needs two records" and got["overloads"] == "1, may be past a level"
    assert listed(page)[0][0] == "0:00:00.0"


def test_a_cursor_where_there_is_no_record(page):
    rows = tuple(LogRecord(a, a + 5, 1.0, 1.0, 1.0, 9, "", 3, 5) for a in (0.0, 5.0, 60.0, 65.0))
    page.show_file(LogFile(page.folder / "made.bin", Log(rows, 4, True, 0, MEASURE["Volts DC"], 995), START))
    page.cursors.put("X1", page.snap("X1", START + 30, None))
    assert page.cursors.at["X1"] == START + 30 and shown(page)["X1"].startswith("No record at")


def test_values_are_shown_in_the_range_the_meter_used(page):
    rows = (LogRecord(0, 5, 150.0, 150.06, 150.12, 9, "", 2, 5), LogRecord(5, 10, 4800.0, 4912.3, 4999.9, 9, "k", 4, 5))
    page.show_file(LogFile(page.folder / "made.bin", Log(rows, 2, True, 9, MEASURE["Ohms"], 995), START))
    got = shown(page)
    assert (got["high"], got["low"]) == ("4.9999 kΩ", "150.00 Ω")
    assert (page.max.text(), page.min.text()) == (got["high"], got["low"])
    page.cursors.put("Y1", 150.06)
    assert page.level_boxes["Y1"].text() == "0.15006"      # in the axis's unit


# -- another log -------------------------------------------------------------
def test_another_log_keeps_a_level_only_for_the_same_function(sample):
    rows = [(12, 12.1, 12.2)] * 5
    sample.cursors.put("X1", sample.middle(30)), sample.cursors.put("Y1", 12.5)
    pick(sample, ABOVE)
    show(sample, rows, started=START + 9000)
    assert sample.cursors.value("X1") is None and sample.cursors.value("Y1") == 12.5
    assert listed(sample) == [("No record matches in this range", "", "")]
    show(sample, rows, kind="Ohms")
    assert sample.cursors.value("Y1") is None and shown(sample)["flagged"] == "Needs Y1"
    assert sample.shade.found is None and sample.level_boxes["Y1"].text() == ""


def test_nothing_is_written(sample):
    raw = DATA / "log-ac-millivolts-995-records.bin"
    shutil.copy(raw, sample.folder)
    sample.open(sample.folder / raw.name)
    before = {p.name: p.read_bytes() for p in sample.folder.iterdir()}
    turn_on(sample, "X1", "X2", "Y1")
    pick(sample, OUTSIDE)
    assert {p.name: p.read_bytes() for p in sample.folder.iterdir()} == before


@pytest.mark.parametrize("size", [(560, 500), (914, 658), (1280, 800), (1920, 1080)])
def test_the_plot_stays_readable(sample, size):
    turn_on(sample, "X1", "X2", "Y1", "Y2")
    pick(sample, OUTSIDE)
    sample.resize(*size)
    for _ in range(5):
        QApplication.processEvents()
    assert sample.plot.height() >= 240
    for value in sample.panel.values.values():
        assert value.isHidden() or value.height() >= value.heightForWidth(value.width())

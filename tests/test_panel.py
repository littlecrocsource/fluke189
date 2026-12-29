"""The measurements, the shading and the flagged tab on Live."""
import math
import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from meterview import cursors, live, panel, theme  # noqa: E402
from meterview.link import Link  # noqa: E402
from meterview.live import LivePage  # noqa: E402
from meterview.measure import ABOVE, BELOW, BETWEEN, OUTSIDE, Flags  # noqa: E402
from meterview.meters.base import Reading  # noqa: E402
from test_measure import sample_values  # noqa: E402


@pytest.fixture
def make(tmp_path):
    """Live with these readings, a quarter second apart and ending now."""
    app = QApplication.instance() or QApplication([])
    made = []

    def build(values, size=(1400, 900)):
        page = LivePage(Link(), tmp_path)
        page.timer.stop()
        page.setStyleSheet(theme.QSS)
        page.resize(*size)
        page.start = math.floor(time.time()) - len(values) / 4
        page.on_reading(page.start, Reading(float(values[0]), "V DC", "", 3))
        s, n = page.series, len(values)          # the rest at once: a long recording would take minutes
        s._t, s._v, s._b, s.n = page.start + np.arange(n) / 4, np.array(values, dtype=float), np.zeros(n, dtype=bool), n
        page.last_time = time.time()
        page.show()
        page.cursor_button.setChecked(True)
        page.draw(time.time())
        app.processEvents()
        made.append(page)
        return page
    yield build
    for page in made:
        page.close()


@pytest.fixture
def sample(make):
    page = make(sample_values())
    page.cursors.put("X1", page.start + 150)
    page.cursors.put("X2", page.start + 520)
    return page


def pick(page, rule):
    page.flag_rule.setCurrentIndex([r for _, r in panel.RULES].index(rule))


def shown(page):
    return {key: item.text() for key, item in page.panel.values.items()}


def listed(page):
    rows = page.flag_table.list
    return [[rows.data(rows.index(r, c)) for c in range(3)] for r in range(rows.rowCount())]


def wait(until, seconds=5):
    end = time.time() + seconds
    while time.time() < end and not until():
        QApplication.processEvents()
        time.sleep(0.005)
    return until()


# -- the values in docs/cursors.md -----------------------------------------
def test_the_sample_above_y1(sample):
    sample.cursors.put("Y1", 12.5)
    pick(sample, ABOVE)
    got = shown(sample)
    clock = panel.moment_text
    assert got["X1"] == f"12.426 V at {clock(sample.start + 150)}" and got["X2"] == f"12.417 V at {clock(sample.start + 520)}"
    assert (got["between"], got["frequency"], got["change"]) == ("6 min 10 s", "2.70 mHz", "−0.009 V")
    assert (got["high"], got["average"], got["low"], got["peak"]) == ("12.712 V", "12.467 V", "12.416 V", "0.296 V")
    assert (got["period"], got["repeats"]) == ("2 min 00 s", "8.33 mHz")
    assert (got["difference"], got["flagged"]) == ("Needs Y1 and Y2", "4×, 1 min 45 s, 28%")
    assert sample.panel.readings.heading.text() == "Readings between X1 and X2"
    assert sample.flag_tab.isVisible() and sample.flag_tab.isChecked() and sample.flag_tab.text() == "Above Y1 (4)"
    assert sample.flag_table.isVisible() and not sample.table.isVisible()
    assert listed(sample) == [[clock(sample.start + 470), "0.25 s", "12.712 V"],
                              *([clock(sample.start + t), "35.0 s", "12.586 V"] for t in (410, 290, 170))]


def test_the_sample_outside(sample):
    sample.cursors.put("Y1", 12.45)
    sample.cursors.put("Y2", 12.65)
    pick(sample, OUTSIDE)
    assert shown(sample)["difference"] == "0.200 V" and shown(sample)["flagged"] == "5×, 4 min 25 s, 72%"
    assert [row[1:] for row in listed(sample)] == [
        ["0.25 s", "Above, 12.712 V"], ["1 min 15 s", "Below, 12.416 V"], ["1 min 25 s", "Below, 12.416 V"],
        ["1 min 25 s", "Below, 12.416 V"], ["20.0 s", "Below, 12.416 V"]]
    assert sample.rate_hint.text() == "1 above, 4 below. Between X1 and X2"


# -- what it needs, and what there is not ----------------------------------
def test_it_says_what_it_needs(sample):
    sample.cursors.clear()
    got = shown(sample)
    assert got["X1"] == got["X2"] == "Off"
    assert {got[k] for k in ("between", "frequency", "change")} == {"Needs X1 and X2"}
    assert got["difference"] == "Needs Y1 and Y2" and got["flagged"] == "Off"
    assert sample.panel.readings.heading.text() == "All readings shown" and got["high"] == "12.712 V"
    pick(sample, OUTSIDE)                                  # turns on what it needs
    assert sample.cursors.value("Y1") and sample.cursors.value("Y2")
    sample.cursors.turn("Y2", False)
    assert shown(sample)["flagged"] == "Needs Y2" and listed(sample)[0][0] == "Needs Y2"
    assert sample.shade.found is None and sample.flag_tab.text() == "Outside Y1 and Y2"


def test_the_tab_comes_and_goes_with_the_rule(sample):
    assert not sample.flag_tab.isVisible()
    pick(sample, BELOW)
    assert sample.flag_tab.isChecked() and sample.flag_table.isVisible()
    sample.cursor_button.setChecked(False)
    assert not sample.flag_tab.isVisible() and sample.event_tab.isChecked() and sample.table.isVisible()
    assert sample.shade.found is None and sample.rate_hint.text() == live.RATE_HINT
    sample.cursor_button.setChecked(True)
    assert sample.flag_tab.isVisible() and len(sample.shade.found)
    pick(sample, None)
    assert not sample.flag_tab.isVisible() and sample.shade.found is None


def test_gaps_and_overloads_are_said(make):
    page = make([5.0] * 100 + [math.nan] * 8 + [5.0] * 100)
    page.series._b[60], page.series._t[60:] = True, page.series._t[60:] + 30
    page.series.gaps.append((page.start + 14.75, page.start + 45))
    page.cursors.put("X1", page.start + 25)
    page.cursors.put("X2", page.start + 56)
    got = shown(page)
    assert got["X1"].startswith("No reading at ") and got["X2"].startswith("OL at ")
    assert got["change"] == "Needs two readings" and got["between"] == "31.0 s"
    assert page.panel.values["overloads"].isVisible() and got["overloads"] == "5, not counted"
    page.cursors.put("Y1", 6)
    pick(page, ABOVE)
    assert shown(page)["overloads"] == "5, may be past a level" and shown(page)["flagged"] == "None"
    assert listed(page) == [["No reading matches in this range", "", ""]]
    page.cursors.put("X2", page.start + 50)
    assert not page.panel.values["overloads"].isVisible()


def test_patterns_are_never_guessed(make):
    page = make(np.sin(2 * np.pi * np.arange(2000) / 3 + 0.3))
    assert (shown(page)["period"], shown(page)["repeats"]) == ("Too fast to measure", "–")
    page = make(np.linspace(1, 2, 2000))
    assert (shown(page)["period"], shown(page)["repeats"]) == ("No repeat found", "–")


def test_both_x_cursors_at_one_moment(sample):
    sample.cursors.put("X2", sample.cursors.value("X1"))
    got = shown(sample)
    assert (got["between"], got["frequency"], got["change"]) == ("0.00 s", "Needs some time between", "0.000 V")
    assert got["high"] == got["low"] == "12.426 V"


def test_converted_units_everywhere(sample):
    sample.cursors.put("Y1", 12.5)
    pick(sample, BETWEEN)
    sample.cursors.put("Y2", 12.65)
    sample.converted.setChecked(True)
    sample.factor.setText("100")
    sample.to_unit.setText("mA")
    try:
        sample.draw(time.time())
        got = shown(sample)
        assert got["X1"].startswith("1242.6 mA at ") and got["peak"] == "29.6 mA" and got["difference"] == "15.0 mA"
        assert listed(sample)[0][2] == "1257.6 to 1258.6 mA"
    finally:
        sample.converted.setChecked(False)


def test_a_change_of_function_leaves_nothing_behind(sample):
    sample.cursors.put("Y1", 12.5)
    pick(sample, ABOVE)
    sample.on_reading(time.time(), Reading(100.0, "Ω", "", 1))
    sample.draw(time.time())
    got = shown(sample)
    assert got["flagged"] == "Needs Y1" and sample.shade.found is None and got["X1"].startswith("No reading at ")
    sample.cursors.clear()
    assert shown(sample)["high"] == "100.0 Ω"


# -- long recordings -------------------------------------------------------
def test_a_long_range_is_measured_in_the_background(make):
    v = np.tile(np.r_[np.full(60, 12.421), np.full(60, 12.581)], 5000)     # 600,000 readings, 42 hours
    v[300_010] = 12.7
    page = make(v)
    page.set_span(None)
    assert shown(page)["high"] != "12.700 V" or page.worker.busy
    assert wait(lambda: shown(page)["high"] == "12.700 V")
    assert shown(page)["period"] == "30.0 s"
    page.cursors.put("Y1", 12.65)
    pick(page, ABOVE)
    assert shown(page)["flagged"] == "Measuring" and page.shade.found is None      # nothing from before is passed off as this
    assert wait(lambda: shown(page)["flagged"] == "1×, 0.25 s, <1%")
    for level in np.linspace(12.4, 12.5, 20):                                      # dragged: the last one counts
        page.cursors.put("Y1", float(level))
    assert wait(lambda: page.flag_tab.text() == "Above Y1 (5,001)" and not page.worker.busy)
    old = page.order + 1, page.generation, False, None, None, None
    page.worker.ask(lambda: time.sleep(0.1) or old, True)
    page.on_reading(time.time(), Reading(100.0, "Ω", "", 1))                       # an answer about another function
    assert wait(lambda: not page.worker.busy) and page.measured is None


def test_new_readings_alone_do_not_keep_it_busy(make):
    page = make(np.tile([1.0, 2.0], 150_000))
    page.set_span(None)
    assert wait(lambda: not page.worker.busy and page.measured)
    page.worker.free_at = time.monotonic() + 100
    order = page.order
    page.on_reading(time.time(), Reading(1.5, "V DC", "", 3))
    page.draw(time.time())
    assert page.order == order
    page.cursors.put("X1", page.start + 100)
    page.cursors.put("X2", page.start + 49_000)            # but what the person does is measured now
    assert page.order > order and wait(lambda: page.panel.readings.heading.text() == "Readings between X1 and X2")


def test_a_very_long_list_stays_whole_and_keeps_its_place(make):
    v = np.zeros(48_000)
    v[::6] = 9.0                                           # 8,000 spikes, each on its own
    page = make(v)
    page.set_span(None)
    page.cursors.put("Y1", 5.0)
    pick(page, ABOVE)
    table = page.flag_table
    assert table.list.rowCount() == 8000 and page.flag_tab.text() == "Above Y1 (8,000)"
    QApplication.processEvents()
    table.verticalScrollBar().setValue(500)
    assert table.verticalScrollBar().value() == 500
    top = table.list.data(table.list.index(table.verticalScrollBar().value(), 0))
    for i, value in enumerate((0.0, 0.0, 0.0, 0.0, 9.0)):
        page.on_reading(page.start + 12_000 + i / 4, Reading(value, "V DC", "", 3))
    page.draw(time.time())
    assert table.list.rowCount() == 8001 and table.verticalScrollBar().value() == 501
    assert table.list.data(table.list.index(501, 0)) == top


# -- shading ---------------------------------------------------------------
def flags_at(*stretches):
    start, end, side = (np.array(q, dtype=float) for q in zip(*stretches))
    return Flags(start, end, start, start, side.astype(int), 1.0, 1.0, 0)


def test_shading(sample):
    view, at = sample.plot.view, sample.start
    left, right = view.viewRange()[0]
    pixel = view.viewPixelSize()[0]
    sample.shade.show_flags(flags_at((at + 100, at + 400, -1), (at + 200, at + 200.25, 1), (at + 590, at + 9999, -1)))
    below, (spike,) = sample.shade.blocks(-1), sample.shade.blocks(1)
    assert below[0] == (at + 100, at + 400) and below[1][1] == right
    assert spike[1] - spike[0] == pytest.approx(3 * pixel, rel=0.01)               # one reading can be seen
    many = np.arange(left, right, pixel / 50)
    sample.shade.show_flags(flags_at(*((t, t, 1) for t in many)))
    assert len(sample.shade.blocks(1)) == 1                # 50 to a pixel are drawn once


def test_shading_is_really_drawn(sample):
    sample.cursors.put("Y1", 12.5)
    def color():
        QApplication.processEvents()
        view = sample.plot.view
        spot = sample.plot.mapFromScene(view.mapViewToScene(cursors.QPointF(sample.start + 187, 12.54)))
        return sample.plot.grab().toImage().pixelColor(spot)
    plain = color()
    pick(sample, ABOVE)
    assert color().blue() > plain.blue() + 15


# -- texts -----------------------------------------------------------------
@pytest.mark.parametrize("seconds, text", [
    (0.25, "0.25 s"), (9.999, "10.0 s"), (35, "35.0 s"), (59.96, "1 min 00 s"), (370, "6 min 10 s"),
    (3599.7, "1 h 00 min 00 s"), (7510, "2 h 05 min 10 s"), (273_900, "3 d 04 h 05 min")])
def test_duration_text(seconds, text):
    assert panel.duration_text(seconds) == text


@pytest.mark.parametrize("hertz, text", [
    (1 / 370, "2.70 mHz"), (1 / 120, "8.33 mHz"), (1.25, "1.25 Hz"), (0.5, "500 mHz"), (12.34, "12.3 Hz"),
    (1 / 259_200, "3.86 µHz")])
def test_hertz_text(hertz, text):
    assert panel.hertz_text(hertz) == text


def test_small_shares_are_not_called_nothing():
    assert [panel.share_text(q) for q in (0, 0.001, 0.284, 0.999, 1)] == ["0%", "<1%", "28%", ">99%", "100%"]


def test_an_older_day_is_named():
    today, long_ago = time.time(), time.time() - 3 * 86400
    assert len(panel.moment_text(today)) == 10
    assert panel.moment_text(long_ago)[:3].isalpha() and "." not in panel.moment_text(long_ago, brief=True)


# -- a small window --------------------------------------------------------
@pytest.mark.parametrize("size", [(914, 594), (940, 700), (1280, 740), (1920, 1000)])
def test_nothing_is_cut_off_and_the_plot_stays_readable(make, size):
    v = sample_values()
    v[700] = math.nan
    page = make(v, size)
    page.cursors.put("Y1", 12.45)
    page.cursors.put("Y2", 12.65)
    pick(page, OUTSIDE)
    page.panel._set(flagged="12,345×, 3 d 04 h 05 min, >99%", X1="1257.62 mA at Dec 27 20:32:30")
    assert wait(lambda: page.lower.widget().height() >= page.lower._needs())
    for _ in range(5):
        QApplication.processEvents()
    assert page.size().width() == size[0] and page.size().height() == size[1]
    assert page.plot.height() >= 240
    for item in page.panel.values.values():
        if item.isVisible():
            need = item.fontMetrics().boundingRect(item.contentsRect(), Qt.TextWordWrap | Qt.AlignRight, item.text())
            assert need.width() <= item.contentsRect().width() and need.height() <= item.contentsRect().height() + 1
    assert page.panel.width() <= page.lower.viewport().width()

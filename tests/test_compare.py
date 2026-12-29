"""The Compare screen, with the mockup's recordings and the pretend meter."""
import os
import time
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton  # noqa: E402

import meterview.compare as compare  # noqa: E402
from fake189 import Fake189  # noqa: E402
from meterview.app import Window  # noqa: E402
from meterview.compare import shift_text, thin_line  # noqa: E402
from meterview.data import Recorder  # noqa: E402
from test_runs import RUNS, pair_of  # noqa: E402

DATA = Path(__file__).parent / "data"


@pytest.fixture
def page(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = Window(None, tmp_path / "rec")
    window.show()
    window.nav.buttons()[2].click()
    app.processEvents()
    assert window.pages.currentWidget() is window.compare
    yield window.compare
    window.close()


@pytest.fixture
def four(page, tmp_path):
    """The mockup's four recordings, each on a different day."""
    page.add([write(tmp_path, r, day) for day, r in enumerate(RUNS)])
    return page


def write(folder, run, day=0, unit="V DC", factor=1.0, name=None):
    rec = Recorder(folder, name or run.name)
    for t, v in zip(run.x, run.y):
        rec.add(1.79e9 + day * 90000 + t, round(v * factor, 3), unit)
    rec.close()
    return rec.path


def row(page, name):
    i = [r.name for r in page.order()].index(name)
    return [page.table.item(i, c).text() for c in range(1, 7)]


def press(page, text):
    next(b for b in page.findChildren(QPushButton) if b.text() == text).click()


def run_of(page, name):
    return next(r for r in page.runs if r.name == name)


# -- as in the mockup -------------------------------------------------------
def test_the_mockup(four):
    page = four
    assert page.headline.text() == "Run 3 differs most from Run 1"
    assert page.detail.text() == "Its average is 0.369 V lower. It falls 0.717 V per hour, while Run 1 holds steady."
    assert row(page, "Run 1") == ["4.985 V", "Reference", "Steady", "4.880", "5.239", "15.0 min"]
    assert row(page, "Run 2") == ["4.950 V", "−0.035 V, −0.7%", "Steady", "4.841", "5.206", "15.0 min"]
    assert row(page, "Run 3") == ["4.616 V", "−0.369 V, −7.4%", "−0.717 V", "4.136", "5.134", "15.0 min"]
    assert row(page, "Run 4") == ["5.335 V", "+0.350 V, +7.0%", "Steady", "5.292", "5.379", "No pattern"]
    assert page.next_name.text() == "Run 5" and len(set(page.colors.values())) == 4
    page.pick(run_of(page, "Run 3"))
    assert page.shift(page.picked) == 0                      # nothing moves until asked
    page.align_button.click()
    assert page.shift_value.text() == "−6.2 min" and page.match_text.text() == "Pattern match 98%"
    assert page.shift(run_of(page, "Run 2")) / 60 == pytest.approx(-5.4, abs=0.11)
    page.zero_button.click()
    assert page.shift_value.text() == "0.0 min" and not any(page.shift(r) for r in page.runs)


def test_shifting_by_hand(four):
    page = four
    page.pick(run_of(page, "Run 4"))
    assert page.match_text.text() == "No pattern to align"
    page.later.click()
    assert page.shift(page.picked) == 6 and page.slider.value() == 1
    page.slider.setValue(-20)
    assert page.shift_value.text() == "−2.0 min"
    page.set_shift(1e9)
    assert page.shift(page.picked) == pytest.approx(RUNS[0].length / 2)
    assert page.offset(page.reference) == 0


def test_another_reference(four):
    page = four
    three = run_of(page, "Run 3")
    page.pick(three)
    page.set_reference(three)
    assert page.order()[0] is three and page.picked.name == "Run 1"
    assert row(page, "Run 3")[1] == "Reference" and row(page, "Run 1")[1] == "+0.369 V, +8.0%"
    assert page.table.horizontalHeaderItem(2).text() == "Against Run 3"
    page.pick(three)                                         # the reference is not shifted
    assert page.picked.name == "Run 1"


def test_views(four):
    page = four
    press(page, "Difference")
    assert len(page.plot.drawn) == 3 and "above or below Run 1" in page.plot.unit.text
    assert page.view_help.text() == "Each recording minus Run 1"
    line = page.values(run_of(page, "Run 4"))[0]
    assert np.nanmean(line) == pytest.approx(0.350, abs=0.001)
    press(page, "Shape only")
    assert len(page.plot.drawn) == 4 and page.plot.unit.text == "Every recording drawn at the same height"
    tall = [np.ptp(page.values(r)[0]) for r in page.runs]
    assert max(tall[:3]) / min(tall[:3]) < 1.2 and tall[3] < tall[0] / 2       # noise is not blown up
    press(page, "As measured")
    assert len(page.plot.drawn) == 4


def test_difference_is_blank_where_the_reference_is_not(four):
    page = four
    two = run_of(page, "Run 2")
    page.pick(two)
    page.set_shift(-600)
    press(page, "Difference")
    line = page.values(two)[0]
    assert np.isnan(line[two.x < 600]).all() and np.isfinite(line[two.x >= 600]).all()


def test_part_to_compare(four):
    page = four
    page.part.setCurrentIndex(2)
    page.show_numbers()
    late = row(page, "Run 3")
    assert late[0] != "4.616 V" and late[4] == "5.123"        # a pulse runs past the 10 minutes
    page.part.setCurrentIndex(1)
    page.plot.view.setXRange(0, 170, padding=0)
    page.on_moved()
    assert row(page, "Run 1")[5] == "No pattern" and "in 2 min 50 s" not in row(page, "Run 1")[2]
    page.fit()
    assert row(page, "Run 3")[0] == "4.616 V"


def test_hiding_and_removing(four, tmp_path):
    page = four
    tick = page.table.cellWidget(1, 0).findChild(QCheckBox)
    tick.click()
    assert run_of(page, "Run 2") in page.hidden and len(page.plot.drawn) == 3
    assert row(page, "Run 2")[0] == "4.950 V"                 # hidden from the plot, not from the table
    page.align_button.click()
    first = page.order()[0]
    page.table.cellWidget(0, 7).click()
    assert first.path.exists() and page.reference.name == "Run 2" and page.table.rowCount() == 3
    assert not any(first in key for key in (*page.shifts, *page.pairs))
    for _ in range(3):
        page.table.cellWidget(0, 7).click()
    assert page.runs == [] and page.headline.text() == "Add recordings to compare"
    page.set_view("Difference"), page.fit(), page.auto_align(), page.no_shift(), page.set_shift(5), page.show_numbers()


# -- other units, logs and gaps ---------------------------------------------
def test_another_unit_gets_the_right_scale(four, tmp_path):
    page = four
    page.add([write(tmp_path, RUNS[1], 9, "Ω", 30, "Ohms")])
    assert row(page, "Ohms")[1] == "Right scale" and row(page, "Ohms")[0].endswith(" Ω")
    assert page.plot.other_unit.text == "Ω" and page.plot.other_values.isVisible()
    assert sum(box is page.plot.other_view for box, _ in page.plot.drawn) == 1
    low, high = page.plot.other_view.viewRange()[1]
    assert low > 100 and high < 200
    page.add([write(tmp_path, RUNS[2], 11, "°C", 5, "Heat")])     # a third unit, now picked, takes the scale
    assert page.plot.other_unit.text == "°C" and row(page, "Ohms")[1] == "Other unit"
    press(page, "Difference")
    assert not page.plot.other_values.isVisible() and len(page.plot.drawn) == 3
    press(page, "Shape only")
    assert len(page.plot.drawn) == 6
    page.auto_align()
    assert page.shift(run_of(page, "Ohms")) / 60 == pytest.approx(-5.4, abs=0.11)


def test_only_other_units(page, tmp_path):
    page.add([write(tmp_path, RUNS[0]), write(tmp_path, RUNS[1], 3, "Ω")])
    assert page.headline.text() == "Nothing else here is in V DC"


def test_a_log_has_a_band_and_its_missed_peak(page, monkeypatch):
    log, live = pair_of()
    monkeypatch.setattr(compare, "load", lambda path: {"log": log, "live": live}[path.name])
    page.add([Path("log"), Path("live")])
    assert page.offset(live) == 60                           # by the clock, before any shift
    assert sum(isinstance(item, compare.FaintBand) for _, item in page.plot.drawn) == 1
    assert page.plot.missed.isVisible() and "max 0.352 V" in page.plot.missed.toPlainText()
    assert page.plot.missed.pos().x() < 150.5 + 20
    page.show_run(live, False)
    assert not page.plot.missed.isVisible()
    page.show_run(live, True)
    page.plot.view.setXRange(0, 100, padding=0)
    page.on_moved()
    assert not page.plot.missed.isVisible()                  # the peak is out of sight
    page.fit()
    press(page, "Shape only")
    assert not page.plot.missed.isVisible()


def test_overload_is_labeled_and_said(page):
    page.add([DATA / "log-ohms-2-records.bin"])
    assert page.headline.text() == "Add another recording"
    assert [x.toPlainText() for x in page.plot.gap_labels if x.isVisible()] == ["Overload, 22 s"]
    assert row(page, "log-ohms-2-records")[4] == "150.12 and OL"
    assert "1 overload" in [x.text() for x in page.table.cellWidget(0, 0).findChildren(QLabel)]
    assert page.blank_text(page.runs[0]) == "1 overload"


def test_long_names_leave_room_for_removing(page, tmp_path):
    """The meter's own file names, at the window's normal size: the x stays in sight."""
    page.add([write(tmp_path, RUNS[i], i, name="fluke189") for i in range(3)])
    QApplication.processEvents()
    table = page.table
    assert table.horizontalHeader().length() <= table.viewport().width()
    name = table.cellWidget(0, 0).findChild(QPushButton)
    assert name.width() >= name.sizeHint().width()
    page.add([DATA / "log-mv-20-records.bin"])                # another unit and a short trend are the widest texts
    QApplication.processEvents()
    assert table.horizontalHeader().length() <= table.viewport().width()


def test_the_window_can_still_be_small(four):
    window = four.window()
    window.resize(400, 300)
    QApplication.processEvents()
    assert window.width() <= 920 and window.height() <= 700
    assert four.slider.width() >= 160 and four.plot.height() >= 200


def test_short_recordings_show_the_change_itself(page):
    page.add([DATA / "log-mv-20-records.bin"])
    assert row(page, "log-mv-20-records")[2] == "−0.471 mV in 19 s"


def test_identical_recordings(page, tmp_path):
    page.add([write(tmp_path, RUNS[0], 0), write(tmp_path, RUNS[0], 2, name="Again")])
    assert page.headline.text() == "No clear difference from Run 1"
    assert page.detail.text() == "Its average is the same. Both hold steady."


# -- adding -----------------------------------------------------------------
def test_what_cannot_be_added_is_said(four, tmp_path):
    page = four
    bad = tmp_path / "bad.csv"
    bad.write_text("hello")
    page.add([bad, tmp_path / "missing.csv", page.runs[0].path])
    said = page.trouble.text()
    assert "bad.csv: It needs a time column" in said and "missing.csv: No such file" in said and "Run 1 is already here" in said
    assert len(page.runs) == 4
    page.add([write(tmp_path, RUNS[0], 20 + i, name=f"More {i}") for i in range(5)])
    assert len(page.runs) == 8 and "Only 8 recordings fit" in page.trouble.text()


def test_same_name_from_another_day(four, tmp_path):
    other = tmp_path / "other"
    path = write(other, RUNS[0], 5)
    four.add([path])
    assert four.runs[-1].name == path.stem


def test_nothing_is_written(four, tmp_path):
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}
    four.auto_align()
    press(four, "Shape only")
    four.remove(four.runs[1])
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()} == before


# -- recording ---------------------------------------------------------------
def test_recording_the_next_one(tmp_path):
    QApplication.instance() or QApplication([])
    Fake189(str(tmp_path / "meter"))
    window = Window(str(tmp_path / "meter"), tmp_path / "rec")
    page, live = window.compare, window.live
    window.link.set_interval(0.05)
    window.show()

    def wait(until, seconds=6):
        end = time.time() + seconds
        while time.time() < end and not until():
            QApplication.processEvents()
            time.sleep(0.005)
        return until()
    assert wait(lambda: live.series.n > 3)
    page.refresh()
    page.how_long.setItemData(0, 0.6)                        # stand in for "1 hour"
    page.rec_button.click()
    assert "Stop recording" in page.rec_button.text() and live.recorder.path.name.startswith("Run 1-live-")
    assert wait(lambda: page.runs)                           # it stops by itself and is laid over the rest
    assert live.recorder is None and page.runs[0].name == "Run 1" and page.next_name.text() == "Run 2"
    page.next_name.setText("a/b: 7")
    page.named = True
    page.how_long.setCurrentIndex(3)
    page.rec_button.click()
    assert live.record_until is None and live.recorder.path.name.startswith("a_b_ 7-live-")
    wait(lambda: live.recorder.count > 3)
    page.rec_button.click()
    assert len(page.runs) == 2 and page.next_name.text() == "a/b: 8"
    live.toggle_recording()                                  # one that Live started is not Compare's
    page.refresh()
    assert page.rec_button.text() == "Live is recording" and not page.rec_button.isEnabled()
    wait(lambda: live.recorder.count > 3)
    live.toggle_recording()
    assert len(page.runs) == 2
    window.close()


# -- small parts --------------------------------------------------------------
def test_thinning_a_line_keeps_spikes_and_gaps():
    x = np.arange(100_000) * 0.25
    y = np.ones(len(x))
    y[54321], y[70000] = 9, np.nan
    tx, ty = thin_line(x, y, 0, x[-1], 500)
    assert len(tx) < 1600 and np.nanmax(ty) == 9 and np.isnan(ty).sum() == 1 and (np.diff(tx) > 0).all()


def test_shift_text():
    assert [shift_text(-372, 6), shift_text(0, 6), shift_text(1.5, 0.5), shift_text(-0.01, 6)] == [
        "−6.2 min", "0.0 min", "+1.5 s", "0.0 min"]

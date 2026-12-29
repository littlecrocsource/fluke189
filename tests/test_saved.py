"""The Saved log screen, with the pretend meter."""
import math
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from fake189 import Fake189  # noqa: E402
from meterview.app import Window  # noqa: E402
from meterview.plot import elapsed_text, gap_text  # noqa: E402

DATA = Path(__file__).parent / "data"
READS = {b"ID", b"QM", b"QD 0", b"QD 2"}


@pytest.fixture
def window(tmp_path, monkeypatch):
    """The app with no cable at all."""
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("meterview.app.ports", lambda: [])
    made = Window(None, tmp_path / "rec")
    made.show()
    made.nav.buttons()[1].click()
    app.processEvents()
    yield made
    made.close()


@pytest.fixture
def metered(tmp_path):
    """The app connected to a pretend meter, already reading."""
    QApplication.instance() or QApplication([])
    fake = Fake189(str(tmp_path / "meter"))
    fake.echo = True
    made = Window(str(tmp_path / "meter"), tmp_path / "rec")
    made.link.set_interval(0.05)
    made.show()
    assert wait(lambda: made.live.series.n > 3)
    yield made, fake
    made.close()
    assert set(fake.asked) <= READS                      # nothing that could change the meter


def wait(until, seconds=8):
    end = time.time() + seconds
    while time.time() < end and not until():
        QApplication.processEvents()
        time.sleep(0.005)
    return until()


def copy(tmp_path, name, code=None):
    raw = bytearray((DATA / name).read_bytes())
    if code is not None:
        raw[17] = code
    path = tmp_path / name
    path.write_bytes(raw)
    return path


def point(page, when):
    spot = page.plot.view.mapViewToScene(QPointF(when, sum(page.plot.view.viewRange()[1]) / 2))
    page.plot.scene().sigMouseMoved.emit(spot)


# -- downloading -----------------------------------------------------------
def test_download_pauses_live_and_then_resumes(metered):
    window, fake = metered
    page, live = window.saved, window.live
    fake.speed = 5000                                    # about 1.5 s
    page.refresh()
    page.get_button.click()
    assert wait(lambda: "%" in page.get_button.text() and "100" not in page.get_button.text())
    assert not page.get_button.isEnabled() and "paused" in page.message.text()
    window.refresh()
    assert "Downloading" in window.status.text() and not window.lost.isVisible()
    assert wait(lambda: page.file)
    n = live.series.n
    download = fake.asked.index(b"QD 2")
    assert b"QD 0" in fake.asked[:download]
    assert wait(lambda: live.series.n > n + 5)           # live carries on by itself
    assert page.file.path.read_bytes() == (DATA / "log-ohms-232-records.bin").read_bytes()
    assert page.file.csv_path.exists() and page.count.text() == "232 of 995"
    assert page.file.started == pytest.approx(time.time() - 18635000 + page.file.log.records[0].start, abs=8)
    assert page.get_button.text() == "Download from meter" and page.get_button.isEnabled()
    assert not page.trouble.isVisibleTo(page)


def test_a_download_does_not_wait_for_a_slow_interval(metered):
    window, fake = metered
    window.link.set_interval(60)
    wait(lambda: False, 0.3)
    window.saved.download()
    assert wait(lambda: window.saved.file, 5)


def test_a_cut_off_download_is_saved_and_said(metered):
    window, fake = metered
    fake.log = fake.log[:1000]
    window.saved.download()
    assert wait(lambda: window.saved.file)
    assert window.saved.file.path.read_bytes() == fake.log
    assert "cut short: 30 of 232" in window.saved.trouble.text()


def test_empty_memory(metered):
    window, fake = metered
    fake.log = b"5\r"
    window.saved.download()
    assert wait(lambda: "empty" in window.saved.trouble.text())
    assert window.saved.file is None and not list(window.saved.folder.glob("*"))
    n = window.live.series.n
    assert wait(lambda: window.live.series.n > n)


def test_a_silent_meter_is_said_and_can_be_retried(metered):
    window, fake = metered
    fake.silent = True
    window.saved.download()
    assert wait(lambda: "did not send its log" in window.saved.trouble.text())
    fake.silent = False
    window.saved.download()
    assert wait(lambda: window.saved.file) and window.saved.trouble.text() == ""


def test_disconnecting_stops_a_download(metered):
    window, fake = metered
    fake.speed = 960
    window.saved.download()
    assert wait(lambda: "%" in window.saved.get_button.text())
    began = time.time()
    window.toggle_link()
    assert time.time() - began < 2 and not window.link.downloading
    assert wait(lambda: "disconnected" in window.saved.trouble.text())
    assert window.saved.file is None


# -- showing ---------------------------------------------------------------
def test_empty_screen(window):
    page = window.saved
    assert window.pages.currentWidget() is page and "Download the meter's log" in page.message.text()
    assert not any(b.isEnabled() for b in (page.get_button, page.note_button, page.export_button, page.image_button))
    page.fit(), page.draw(), page.on_point(1), page.on_click(1), page.on_double_click()


def test_details_of_a_log_without_times(window, tmp_path):
    page = window.saved
    page.open(copy(tmp_path, "log-mv-20-records.bin"))
    assert (page.count.text(), page.max.text(), page.min.text()) == ("20 of 995", "0.690 mV", "−0.270 mV")
    assert page.measuring.currentText() == "Millivolts DC" and not page.measuring.isEnabled()
    assert page.start.text() == "Not known" and "time from the start" in page.message.text()
    assert page.plot.times.elapsed and page.plot.unit.text == "mV DC"


def test_a_log_with_times_uses_the_clock(window, tmp_path):
    page = window.saved
    path = copy(tmp_path, "log-ohms-2-records.bin")
    path.with_suffix(".csv").write_text(
        "est_start_time,start_s,end_s,min,avg,max,samples,status\n"
        "2026-12-28 11:38:05,0.0,33.4,1,1,1,1,0x04\n2026-12-28 11:38:38,33.4,55.8,,,,1,0xc1\n")
    page.open(path)
    assert page.start.text() == "Dec 28, 11:38:05" and page.end.text() == "Dec 28, 11:39:00"
    assert not page.plot.times.elapsed and "time from the start" not in page.message.text()


def test_overload_is_blank_and_labeled(window, tmp_path):
    page = window.saved
    page.open(copy(tmp_path, "log-ohms-2-records.bin"))
    assert [text for *_, text in page.blanks()] == ["Overload, 22 s"]
    assert [x.toPlainText() for x in page.plot.gap_labels if x.isVisible()] == ["Overload, 22 s"]
    point(page, 50)
    assert "Record 2" in page.record_text.text() and "Max OL" in page.record_text.text()


def test_zooming_inside_one_record_still_shows_it(window, tmp_path):
    page = window.saved
    page.open(copy(tmp_path, "log-ohms-2-records.bin"))
    page.draw(10, 12)
    assert page.plot.band.path.boundingRect().width() == pytest.approx(33.4)


def test_band_and_lines(window, tmp_path):
    page = window.saved
    band, lines = (next(b for b in page.findChildren(QPushButton) if b.text() == name) for name in ("Band", "Lines"))
    lines.click()                                        # before any file is open
    page.open(copy(tmp_path, "log-mv-20-records.bin"))
    plot = page.plot
    assert lines.isChecked() and not plot.band.isVisible() and plot.high.isVisible() and plot.low.isVisible()
    assert max(plot.high.getData()[1]) == pytest.approx(0.00069)
    assert min(plot.low.getData()[1]) == pytest.approx(-0.00027)
    page.draw(2, 8)
    band.click()
    assert plot.band.isVisible() and not plot.high.isVisible()
    assert plot.view.viewRange()[0] == pytest.approx([2, 8])         # the zoom stays


def test_pointing_holding_and_double_click(window, tmp_path):
    page = window.saved
    page.open(copy(tmp_path, "log-mv-20-records.bin"))
    assert page.index == 0                               # starts on the highest
    point(page, page.middle(5))
    assert page.index == 5 and page.line.value() == page.middle(5)
    page.plot.view.clicked.emit(page.middle(5))
    point(page, page.middle(9))
    assert page.held and page.index == 5
    page.plot.view.clicked.emit(page.middle(9))          # a double click begins with a click
    page.plot.view.fit.emit()
    assert page.held and page.index == 5
    page.plot.view.clicked.emit(page.middle(9))
    point(page, page.middle(9))
    assert not page.held and page.index == 9


# -- notes, units and export ------------------------------------------------
def test_notes_come_back(window, tmp_path):
    page = window.saved
    path = copy(tmp_path, "log-mv-20-records.bin")
    page.open(path)
    page.ask_note()
    assert "Click a record" in page.trouble.text()
    page.on_point(page.middle(5)), page.on_click(0)
    page.add_note("Load connected")
    assert not page.held and len(page.plot.notes) == 1
    page.open(copy(tmp_path, "log-ohms-2-records.bin"))
    assert page.plot.notes == []
    page.open(path)
    assert [round(n.value(), 2) for n in page.plot.notes] == [round(page.middle(5), 2)]
    assert path.read_bytes() == (DATA / path.name).read_bytes()


def test_a_note_that_cannot_be_saved_is_not_shown(window, tmp_path, monkeypatch):
    page = window.saved
    page.open(copy(tmp_path, "log-mv-20-records.bin"))

    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr("meterview.logfile.os.replace", full)
    page.on_click(0)
    page.add_note("lost")
    assert page.plot.notes == [] and "No space left" in page.trouble.text()


def test_an_unknown_code_is_shown_and_asked(window, tmp_path):
    page = window.saved
    path = copy(tmp_path, "log-mv-20-records.bin", code=0x12)
    page.open(path)
    assert "0x12 is not known" in page.message.text() and page.max.text() == "0.690 m?"
    assert page.measuring.isEnabled() and page.measuring.currentIndex() == -1
    page.on_choose(page.measuring.findText("Other"))
    assert page.other.isVisible() and page.file.measure is None
    page.other.setText(" bar ")
    page.other.editingFinished.emit()
    assert page.max.text() == "0.690 mbar" and page.plot.unit.text == "mbar"
    page.open(path)
    assert page.other.text() == "bar" and page.measuring.currentText() == "Other"
    page.on_choose(page.measuring.findText("Volts DC"))
    assert page.max.text() == "0.690 mV" and not page.other.isVisible()
    other = tmp_path / "another"
    other.mkdir()
    page.open(copy(other, "log-mv-20-records.bin", code=0x12))
    assert page.file.measure is None and page.measuring.currentIndex() == -1


def test_closing_keeps_a_unit_still_being_typed(window, tmp_path):
    page = window.saved
    path = copy(tmp_path, "log-mv-20-records.bin", code=0x12)
    page.open(path)
    page.on_choose(page.measuring.findText("Other"))
    page.other.setText("bar")
    window.close()
    page.open(path)
    assert page.file.measure.unit == "bar"


def test_export_never_writes_over_a_raw_log(window, tmp_path):
    page = window.saved
    path = copy(tmp_path, "log-mv-20-records.bin")
    page.open(path)
    page.export_to(path)
    assert path.read_bytes() == (DATA / path.name).read_bytes()
    assert (tmp_path / "log-mv-20-records.bin.csv").read_text().startswith("start_time,")


def test_opening_what_is_not_a_log(window, tmp_path):
    page = window.saved
    bad = tmp_path / "bad.bin"
    bad.write_bytes(b"hello")
    page.open(copy(tmp_path, "log-mv-20-records.bin"))
    page.open(bad)
    assert "not a Fluke 189 log" in page.trouble.text() and page.count.text() == "20 of 995"
    page.open(tmp_path / "missing.bin")
    assert "No such file" in page.trouble.text()


def test_every_log_can_be_drawn(window):
    for path in sorted(DATA.glob("*.bin")):
        window.saved.open(path)
        assert window.saved.file.path == path and not math.isnan(window.saved.line.value())
        assert not path.with_suffix(".csv").exists()     # opening alone writes nothing


# -- words -----------------------------------------------------------------
def test_time_from_the_start():
    assert [elapsed_text(3725), elapsed_text(1.25, 0.1), elapsed_text(-5), elapsed_text(59.99, 1)] == [
        "1:02:05", "0:00:01.2", "−0:00:05", "0:01:00"]


def test_mixed_labels():
    assert gap_text(["Overload, 3 s", "Overload, 9 s"]) == "Overload, 3 s + 9 s"
    assert gap_text(["Overload, 3 s", "No record, 9 s"]) == "Overload, 3 s + No record, 9 s"

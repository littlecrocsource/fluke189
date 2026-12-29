import ast
import csv
import math
import os
import time
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from fake189 import Fake189  # noqa: E402
from meterview.app import Window  # noqa: E402
from meterview.data import Conversion, Recorder, Series, Stats  # noqa: E402
from meterview.meters.base import SETTLING  # noqa: E402
from meterview.meters.fluke189 import Fluke189, parse  # noqa: E402


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def run(app, seconds, until=lambda: False):
    end = time.time() + seconds
    while time.time() < end and not until():
        app.processEvents()
        time.sleep(0.005)
    return until()


@pytest.mark.parametrize("text, value, unit, prefix, decimals", [
    ("+0.271 mV DC", 0.000271, "V DC", "m", 3),
    ("-12.4031 V DC", -12.4031, "V DC", "", 4),
    ("+150.09 Ohms", 150.09, "Ω", "", 2),
    ("+4.7012 kOhms", 4701.2, "Ω", "k", 4),
    ("+23.4 Deg C", 23.4, "°C", "", 1),
    ("+60.01 Hz", 60.01, "Hz", "", 2),
    ("+0.12 uA DC", 1.2e-7, "A DC", "u", 2),
    ("+000.13  Ohms", 0.13, "Ω", "", 2),
])
def test_parse(text, value, unit, prefix, decimals):
    got = parse(text)
    assert got.value == pytest.approx(value)
    assert (got.unit, got.prefix, got.decimals) == (unit, prefix, decimals)


@pytest.mark.parametrize("text, unit, prefix", [
    ("+ Out of range. mV DC", "V DC", "m"),
    ("- Out of range. Deg C", "°C", ""),
    ("+ Out of range.  Ohms", "Ω", ""),
    ("+ Out of range. uFarads", "F", "u"),
])
def test_overload(text, unit, prefix):
    got = parse(text)
    assert got.overload and (got.unit, got.prefix) == (unit, prefix)


def replay(name):
    """Run replies recorded from the real meter through the driver."""
    now = [0.0]
    meter = Fluke189(clock=lambda: now[0])
    out = []
    for line in (Path(__file__).parent / name).read_text().splitlines():
        stamp, _, raw = line.split(" ", 2)
        raw = ast.literal_eval(raw)
        if raw:
            now[0] = float(stamp)
            got = meter.judge(parse(raw[5:-1].decode()))
            if got is not SETTLING:
                out.append((now[0], got))
    return out


def test_turning_the_dial_makes_no_false_readings():
    """The leads were shorted or open, and the last position read a 12 V battery."""
    got = replay("dial-turn.txt")
    seen = {}
    for _, r in got:
        assert "OFF" not in r.unit
        seen.setdefault((r.prefix, r.unit), []).append(r.value)
    limits = {("", "Ω"): (0.10, 0.20), ("m", "V DC"): (-1e-5, 1e-5), ("", "V DC"): (-0.001, 12.6), ("", "°C"): (19, 21)}
    for key, (low, high) in limits.items():
        values = [v for v in seen[key] if not math.isnan(v)]
        assert values and min(values) >= low and max(values) <= high, key
    volts = [v for v in seen[("", "V DC")]]
    assert all(abs(v) < 0.001 or v > 12.5 for v in volts)          # no stale numbers, no false OL
    assert not any(math.isnan(v) for v in seen[("m", "V DC")] + seen[("", "°C")])
    assert ("m", "Ω") not in seen                                  # a glitch, never a range
    assert all(math.isnan(v) for v in seen[("", "A DC")])          # a real, lasting overload
    assert len(got) > 0.8 * 1142                                   # and little is thrown away


def test_the_first_reading_after_connecting_must_settle():
    now = [100.0]
    meter = Fluke189(clock=lambda: now[0])
    assert meter.judge(parse("-0.00 Ohms")) is SETTLING
    now[0] += 0.3
    assert meter.judge(parse("+0.16 Ohms")) is SETTLING
    now[0] += 0.4
    assert meter.judge(parse("+0.16 Ohms")).value == 0.16


def test_garbage_is_not_a_reading():
    assert parse("??") is None


def test_thinning_keeps_a_single_spike():
    s = Series()
    for i in range(100_000):
        s.append(1000 + i * 0.25, 9.0 if i == 54321 else 1.0)
    x, low, avg, high = s.thin(1000, 26000, 500)
    assert len(x) < 520 and np.nanmax(high) == 9.0 and np.nanmin(low) == 1.0
    assert 1.0 < np.nanmax(avg) < 1.1


def test_thinning_in_parts_changes_nothing(monkeypatch):
    s, t = Series(), 0.0
    for i in range(3000):
        gap = i % 700 == 650
        t += 0.25 + 20 * gap
        s.append(t, math.nan if i % 500 < 9 else math.sin(i / 30) + (i == 1234), gap)
    for window in (0, 15):
        monkeypatch.setattr("meterview.data.CHUNK", 10_000)
        whole = s.thin(20, 700, 200, window)
        monkeypatch.setattr("meterview.data.CHUNK", 77)
        for a, b in zip(whole, s.thin(20, 700, 200, window)):
            np.testing.assert_allclose(a, b, rtol=1e-9, atol=1e-12)


def test_no_line_across_a_gap():
    s = Series()
    for t in (0, 1, 2, 60, 61):
        s.append(t, 1.0, gap=t == 60)
    x, *_ = s.thin(0, 61, 1000)
    assert np.isnan(x).sum() == 1 and s.gaps == [(2, 60)]


def test_overload_does_not_spoil_statistics():
    stats = Stats()
    for v in (1.0, math.nan, 3.0):
        stats.add(v)
    assert (stats.low, stats.average, stats.high) == (1.0, 2.0, 3.0)


def test_conversion():
    clamp = Conversion(100, "mA", "m", "V DC")
    assert clamp(0.000271) == pytest.approx(27.1)
    assert clamp.applies("V DC") and not clamp.applies("Ω")


def test_recorder_never_overwrites(tmp_path):
    first, second = Recorder(tmp_path, "x"), Recorder(tmp_path, "x")
    assert first.path != second.path
    first.close(), second.close()


def test_whole_window(app, tmp_path):
    fake = Fake189(str(tmp_path / "meter"))
    level = [0.271]
    fake.reply = lambda: f"{level[0]:+.3f} mV DC"
    w = Window(str(tmp_path / "meter"), tmp_path / "rec")
    w.show()
    live = w.live
    w.link.set_interval(0.05)
    assert run(app, 5, lambda: live.series.n > 5)
    run(app, 0.6)
    assert live.now.text() == "0.271" and live.now_unit.text() == "mV DC" and w.title.text() == "Fluke 189"

    live.converted.setChecked(True)
    live.factor.setText("100"), live.to_unit.setText("mA")
    run(app, 0.3)
    assert (live.now.text(), live.now_unit.text()) == ("27.1", "mA")
    live.factor.setText("oops")
    live.factor.setText("100")

    live.toggle_recording()
    assert run(app, 5, lambda: live.series.n > 60)
    level[0] = 0.9
    run(app, 0.4)
    level[0] = 0.271
    assert any(e[1] == "New maximum" for e in live.events)
    live.add_note(time.time(), "Load connected")

    fake.silent = True
    assert run(app, 8, lambda: live.lost)
    run(app, 0.5)
    assert live.now.text() == "- - -" and w.lost.isVisible()
    fake.silent = False
    assert run(app, 8, lambda: not live.lost)
    run(app, 0.3)
    assert len(live.series.gaps) == 1 and live.gap_event is None

    fake.reply = lambda: "+ Out of range. mV DC"
    run(app, 1.2)
    assert live.now.text() == "OL"
    fake.reply = lambda: "+150.09 Ohms"
    run(app, 1.3)
    assert live.now_unit.text() == "Ω" and live.unit == "Ω"      # conversion does not touch ohms

    for style in ("Lines", "Band"):
        live.set_style(style)
    for i in range(3):
        live.axis.setCurrentIndex(i)
    live.axis.setCurrentIndex(0)
    live.cursor_button.setChecked(True)
    for button in live.cursor_buttons.values():
        button.click()
    for span in (60, 3600, None, 600):
        live.set_span(span)
    live.reading_tab.setChecked(True)
    run(app, 0.4)
    assert all(live.cursors.value(name) is not None for name in ("X1", "X2", "Y1", "Y2"))

    path = live.recorder.path
    live.toggle_recording()
    assert live.rec_file.text().splitlines()[0] == path.name     # alone on its line
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    assert rows[0]["unit"] == "V DC" and float(rows[0]["converted"]) == pytest.approx(27.1)
    notes = [r["note"] for r in rows if r["note"]]
    assert notes == ["Load connected", "no reading"]
    assert any(r["value"] == "OL" for r in rows)
    times = [float(r["elapsed_s"]) for r in rows if r["value"]]
    assert times == sorted(times)
    w.close()


def test_cable_pulled_and_replaced(app, tmp_path):
    path = str(tmp_path / "meter")
    w = Window(path, tmp_path / "rec")           # nothing there yet
    run(app, 0.5)
    assert "not there" in w.live.problem
    Fake189(path)
    assert run(app, 5, lambda: w.live.series.n > 0)
    w.close()

"""Opening recordings and comparing them, without a screen."""
import datetime as dt
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from meterview.data import Recorder
from meterview.meters.fluke189 import decode_log
from meterview.runs import (Pair, base_offset, even, load, make_run, only_the_log_saw, run_name, scale_for, study)

DATA = Path(__file__).parent / "data"
HOUR = np.arange(600) * 6.0


def mock(base, slope, amp, phase, seed, name="x"):
    """The recordings drawn in the mockup, with the numbers from its source."""
    m = HOUR / 60
    on = (amp > 0) & (np.mod(m - phase, 15) < 4)
    i = np.arange(600)
    y = base + slope * m / 60 + on * amp + 0.012 * np.sin(i * 1.7 + seed) + 0.008 * np.sin(i * 4.3 + seed * 2)
    return make_run(name, Path(name), "V DC", HOUR, np.round(y, 3))


RUNS = [mock(4.9, 0, 0.32, 3, 0, "Run 1"), mock(4.86, 0.01, 0.32, 8.4, 1, "Run 2"),
        mock(4.92, -0.78, 0.32, 9.2, 2, "Run 3"), mock(5.31, 0.05, 0, 0, 3, "Run 4")]


# -- the numbers in the mockup ----------------------------------------------
def test_the_table_in_the_mockup():
    got = [study(r) for r in RUNS]
    assert [round(g.average, 2) for g in got] == pytest.approx([4.985, 4.950, 4.616, 5.335], abs=0.006)
    assert [g.steady for g in got] == [True, True, False, True]
    assert got[2].per_hour == pytest.approx(-0.72, abs=0.02)
    assert [g.low for g in got] == pytest.approx([4.880, 4.841, 4.136, 5.292], abs=0.002)
    assert [g.high for g in got] == pytest.approx([5.239, 5.206, 5.134, 5.379], abs=0.002)
    assert [g.period and round(g.period / 60, 1) for g in got] == [15.0, 15.0, 15.0, None]


def test_auto_align_as_in_the_mockup():
    two, three = Pair(RUNS[0], RUNS[1]), Pair(RUNS[0], RUNS[2])
    assert two.best() / 60 == pytest.approx(-5.4, abs=0.11) and three.best() / 60 == pytest.approx(-6.2, abs=0.11)
    assert three.at(three.best()) > 0.95 > three.at(0)
    assert Pair(RUNS[0], RUNS[3]).best() is None             # nothing there to align


def test_align_works_across_units_and_gaps():
    y = RUNS[1].y * 1000 + 7
    y[200:230] = np.nan
    other = make_run("ohms", Path("o"), "Ω", HOUR, y)
    assert Pair(RUNS[0], other).best() / 60 == pytest.approx(-5.4, abs=0.11)


def test_noise_has_no_pattern_and_no_trend():
    noise = np.random.default_rng(5).normal(1, 0.01, 3000)
    got = study(make_run("n", Path("n"), "V DC", np.arange(3000) * 0.25, noise))
    assert got.period is None and got.steady


def test_a_part_of_a_run():
    whole, late = study(RUNS[2]), study(RUNS[2], 1800, 3600)
    assert late.average < whole.average - 0.15 and late.high < whole.high
    assert study(RUNS[2], 5000, 6000) is None


def test_even_steps_keep_the_average_and_the_gaps():
    x = np.r_[np.arange(0, 100, 0.25), 150.0, np.arange(200, 300, 0.25)]
    y = np.where(x == 150, np.nan, 2.0)
    v = even(make_run("g", Path("g"), "", x, y), 10)
    assert len(v) == 30 and np.isnan(v[11:19]).all() and v[:9] == pytest.approx(2.0) and v[21:] == pytest.approx(2.0)


# -- opening ----------------------------------------------------------------
@pytest.mark.parametrize("name, unit", [
    ("log-ohms-232-records", "Ω"), ("log-mv-20-records", "V DC"), ("log-ohms-2-records", "Ω")])
def test_opening_a_meter_log(name, unit):
    run = load(DATA / f"{name}.bin")
    records = [r for r in decode_log(run.path.read_bytes()).records if not math.isnan(r.average)]
    average = sum(r.average * r.samples for r in records) / sum(r.samples for r in records)
    assert run.is_log and run.unit == unit and run.started is None and run.name == name
    assert study(run).average == pytest.approx(average)
    assert run.overload == (name == "log-ohms-2-records")
    assert [why for *_, why in run.blanks] == (["Overload"] if run.overload else [])


def test_a_log_csv_uses_its_bin_and_works_without_it(tmp_path):
    from meterview.logfile import LogFile
    saved = LogFile.save(tmp_path, "Run 7", (DATA / "log-ohms-232-records.bin").read_bytes(), 1e9)
    saved.add_note(5.0, "a note")
    first = load(saved.csv_path)
    saved.path.unlink()
    second = load(saved.csv_path)
    assert first.name == second.name == "Run 7" and first.unit == second.unit == "Ω" and second.is_log
    assert np.allclose(first.y, second.y, rtol=1e-7) and first.started == pytest.approx(second.started, abs=0.002)


def test_opening_a_live_recording(tmp_path):
    rec = Recorder(tmp_path, "Run 5")
    zero = rec.started.timestamp()
    for i in range(40):
        if i == 20:
            rec.note(zero + 5, "no reading")
        if i == 30:
            rec.note(zero + 17.4, "Load connected")
        rec.add(zero + 0.25 * i + (10 if i >= 20 else 0), math.nan if i == 35 else 1 + i / 1000, "V DC")
    rec.close()
    run = load(rec.path)
    assert run.name == "Run 5" and run.unit == "V DC" and run.overload and not run.is_log
    assert run.started == pytest.approx(zero, abs=0.01) and run.length == pytest.approx(19.75)
    assert np.isnan(run.y).sum() == 2                         # the gap and the overload; a note is neither
    assert [(round(a, 2), round(b, 2), why) for a, b, why in run.blanks] == [
        (4.75, 15.0, "No reading"), (18.75, 19.0, "Overload")]


def test_turning_the_dial_uses_the_main_unit(tmp_path):
    rec = Recorder(tmp_path, "fluke189")
    for i in range(30):
        rec.add(rec.started.timestamp() + i, 5.0, "V DC" if i < 25 else "Ω")
    rec.close()
    run = load(rec.path)
    assert run.unit == "V DC" and "5 readings in another unit" in run.notice and not run.overload
    assert run.name.startswith("Live ")


@pytest.mark.parametrize("text, unit, second, value", [
    ("time (min);Voltage (mV)\n0;1,5\n1;2,5\n2;3,5\n", "V", 60, 0.0015),
    ("Timestamp,Channel,Temp [°C]\n2026-12-28 10:00:00,A,20.5\n2026-12-28 10:00:30,A,21\n", "°C", 30, 20.5),
    ("0,1.5\n2,1.6\n4,1.7\n", "", 2, 1.5),
    ("t\tvalue\tunit\n0:00:05\t3\tkΩ\n0:00:15\t4\tkΩ\n", "Ω", 10, 3000),
])
def test_opening_other_csv_files(tmp_path, text, unit, second, value):
    path = tmp_path / "other.csv"
    path.write_text(text, encoding="utf-8")
    run = load(path)
    assert (run.unit, run.x[1], run.y[0]) == (unit, second, pytest.approx(value))


@pytest.mark.parametrize("text, says", [
    ("", "time column"), ("hello\n", "time column"), ("time,name\n1,a\n2,b\n", "time column"),
    ("time,value\n1,2\n", "too few"), ("time,value\n1,2\n2,x\n", "Line 3"), ("time,value\n5,2\n3,2\n4,1\n", "backwards")])
def test_files_that_cannot_be_compared_say_why(tmp_path, text, says):
    path = tmp_path / "bad.csv"
    path.write_text(text)
    with pytest.raises(ValueError, match=says):
        load(path)


def test_opening_changes_nothing(tmp_path):
    for path in DATA.glob("*.bin"):
        shutil.copy(path, tmp_path)
        load(tmp_path / path.name)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == {p.name: p.read_bytes() for p in DATA.glob("*.bin")}


def test_names():
    assert run_name(Path("Run 5-live-20261228-150000.csv")) == "Run 5"
    assert run_name(Path("Run 5-log-20261228-150000-2.bin")) == "Run 5"
    assert run_name(Path("fluke189-live-20261208-150000.csv")) == "Live Dec 8, 15:00"
    assert run_name(Path("fluke189-log-20261228-150000.bin")) == "Log Dec 28, 15:00"
    assert run_name(Path("bench test.csv")) == "bench test"


# -- together ---------------------------------------------------------------
def pair_of(spike=0.352, live_from=60.0):
    """A 1 s log and a live recording that started a minute later. Only the log has the spike."""
    t = 1e9
    start = np.arange(300.0)
    low, mean, high = np.full(300, 0.09), np.full(300, 0.1), np.full(300, 0.11)
    high[150] = spike
    x = np.column_stack([start, start + 1]).ravel()
    twice = lambda q: np.repeat(q, 2)
    log = make_run("log", Path("log"), "V DC", x, twice(mean), twice(low), twice(high), started=t, is_log=True)
    lx = np.arange(0, 180, 0.25)
    live = make_run("live", Path("live"), "V DC", lx, np.round(0.1 + 0.01 * np.sin(lx * 7), 3), started=t + live_from)
    return log, live


def test_overlapping_recordings_sit_by_the_clock():
    log, live = pair_of()
    assert base_offset(log, live) == 60 and base_offset(live, log) == -60
    log.started -= 5000
    assert base_offset(log, live) == 0


def test_a_peak_only_the_log_saw():
    log, live = pair_of()
    got = only_the_log_saw(log, live)
    assert (got.when, got.value, got.kind, got.more) == (150.5, 0.352, "max", 0)
    assert only_the_log_saw(live, log) is None
    assert only_the_log_saw(*pair_of(spike=0.112)) is None                 # nothing that stands out
    assert only_the_log_saw(*pair_of(live_from=200.0)) is None             # live was not running yet
    live.y[(live.x > 85) & (live.x < 95)] = np.nan
    assert only_the_log_saw(log, live) is None                             # live had a gap there


def test_writing_values():
    s = scale_for(RUNS)
    assert (s.name, s.short, s.text(4.9851), s.signed(-0.369), s.signed(0.35)) == ("V DC", "V", "4.985 V", "−0.369 V", "+0.350 V")
    small = scale_for([load(DATA / "log-mv-20-records.bin")])
    assert small.text(0.00069) == "0.690 mV"
    ohms = scale_for([load(DATA / "log-ohms-232-records.bin")])
    assert ohms.text(0.16) == "0.16 Ω" and ohms.text(0.1271, 1) == "0.127 Ω"
    assert scale_for([make_run("t", Path("t"), "°C", [0, 1, 2], [0.01, 0.02, 0.05])]).prefix == ""

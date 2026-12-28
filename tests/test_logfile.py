"""A saved log on disk: the raw .bin is never changed, and the CSV beside it is never damaged."""
import csv
import datetime as dt
import os
import time
from pathlib import Path

import pytest

import meterview.logfile as logfile
from meterview.logfile import LogFile
from meterview.meters.base import Measure

DATA = Path(__file__).parent / "data"
OHMS = (DATA / "log-ohms-2-records.bin").read_bytes()
MANY = (DATA / "log-ohms-232-records.bin").read_bytes()
UNKNOWN = OHMS[:17] + b"\x12" + OHMS[18:]
OLD = """est_start_time,start_s,end_s,min,avg,max,samples,status
2026-12-28 11:38:05,0.0,33.4,150.06,150.088659,150.12,1186,0x04
2026-12-28 11:38:38,33.4,55.8,,,,1,0xc1
"""


def rows(path):
    with open(path, newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def put(folder, raw=OHMS, text=None):
    path = folder / "log.bin"
    path.write_bytes(raw)
    if text is not None:
        path.with_suffix(".csv").write_text(text, encoding="utf-8")
    return path


def test_a_download_is_saved_raw_with_a_csv(tmp_path):
    zero = time.time() - 18635000
    saved = LogFile.save(tmp_path, "fluke189", MANY, zero)
    assert saved.path.read_bytes() == MANY and saved.path.name.startswith("fluke189-log-")
    lines = rows(saved.csv_path)
    assert len(lines) == 232 and lines[0]["unit"] == "Ω" and lines[0]["meter_code"] == "0x09"
    first = dt.datetime.fromisoformat(lines[0]["start_time"]).timestamp()
    assert first == pytest.approx(zero + saved.log.records[0].start, abs=0.002)
    again = LogFile.open(saved.path)
    assert again.started == pytest.approx(saved.started, abs=0.002) and not again.foreign_csv


def test_two_downloads_in_one_second_do_not_collide(tmp_path):
    assert LogFile.save(tmp_path, "x", OHMS, None).path != LogFile.save(tmp_path, "x", OHMS, None).path


def test_empty_memory_saves_nothing_but_garbage_is_kept(tmp_path):
    with pytest.raises(ValueError, match="empty"):
        LogFile.save(tmp_path, "x", b"5\r", None)
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(ValueError, match="saved as x-log-"):
        LogFile.save(tmp_path, "x", b"0\rQD,oops", None)
    assert [p.read_bytes() for p in tmp_path.iterdir()] == [b"0\rQD,oops"]


def test_a_reset_meter_clock_gives_no_times(tmp_path):
    assert LogFile.save(tmp_path, "x", MANY, time.time() - 100).started is None


def test_without_a_csv_there_are_no_times_and_none_is_made(tmp_path):
    opened = LogFile.open(put(tmp_path))
    assert opened.started is None and opened.length == pytest.approx(55.8)
    assert not opened.csv_path.exists()


def test_times_from_an_older_csv(tmp_path):
    opened = LogFile.open(put(tmp_path, text=OLD))
    assert opened.started == dt.datetime(2026, 12, 28, 11, 38, 5).timestamp()
    opened.add_note(16.7, "Load connected")
    again = LogFile.open(opened.path)                    # now in the app's own format
    assert again.started == opened.started and again.notes == [(16.7, "Load connected")]


@pytest.mark.parametrize("text", [
    "time,value\n1,2\n", "", OLD.replace("33.4", "34.4"), OLD.rsplit("2026", 1)[0], "\x00garbage"])
def test_a_csv_of_something_else_is_left_alone(tmp_path, text):
    opened = LogFile.open(put(tmp_path, text=text))
    assert opened.foreign_csv and opened.started is None
    with pytest.raises(OSError):
        opened.add_note(1, "x")
    assert opened.csv_path.read_text(encoding="utf-8") == text and opened.notes == []


def test_notes_keep_commas_quotes_and_lines(tmp_path):
    opened = LogFile.open(put(tmp_path, text=OLD))
    for at, text in ((40, 'he said "5 V", twice'), (2, "first\nsecond")):
        opened.add_note(at, text)
    assert LogFile.open(opened.path).notes == [(2, "first\nsecond"), (40, 'he said "5 V", twice')]


@pytest.mark.parametrize("broken", ["replace", "fsync"])
def test_a_failed_save_damages_nothing(tmp_path, monkeypatch, broken):
    opened = LogFile.open(put(tmp_path, text=OLD))
    opened.add_note(1, "kept")
    before = opened.csv_path.read_bytes()

    def fail(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(logfile.os, broken, fail)
    with pytest.raises(OSError):
        opened.add_note(2, "lost")
    assert opened.csv_path.read_bytes() == before and opened.notes == [(1, "kept")]
    assert opened.path.read_bytes() == OHMS
    assert sorted(p.name for p in tmp_path.iterdir()) == ["log.bin", "log.csv"]      # no temporary file left


def test_a_chosen_unit_belongs_to_one_file(tmp_path):
    opened = LogFile.open(put(tmp_path, UNKNOWN))
    assert opened.measure is None and opened.log.code == 0x12
    opened.choose(Measure("Other", "bar"))
    assert {(r["measuring"], r["unit"], r["meter_code"]) for r in rows(opened.csv_path)} == {("Other", "bar", "0x12")}
    assert LogFile.open(opened.path).measure == Measure("Other", "bar")
    (tmp_path / "b").mkdir()
    assert LogFile.open(put(tmp_path / "b", UNKNOWN)).measure is None
    assert opened.path.read_bytes() == UNKNOWN


def test_a_known_code_cannot_be_overruled(tmp_path):
    opened = LogFile.open(put(tmp_path))
    opened.choose(Measure("Volts DC", "V DC"))
    assert opened.measure.name == "Ohms" and not opened.csv_path.exists()
    opened.write_csv()
    text = opened.csv_path.read_text(encoding="utf-8").replace("Ohms", "Volts DC").replace("Ω", "V DC")
    opened.csv_path.write_text(text, encoding="utf-8")
    assert LogFile.open(opened.path).measure.name == "Ohms"


def test_overload_is_written_as_ol(tmp_path):
    saved = LogFile.save(tmp_path, "x", OHMS, None)
    assert [r["max"] for r in rows(saved.csv_path)] == ["150.12", "OL"]

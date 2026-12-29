"""The driver's log decoder, on every real log in tests/data."""
import math
import struct
from pathlib import Path

import pytest

import fluke189 as tool
from meterview.meters.base import MEASURES
from meterview.meters.fluke189 import decode_log

DATA = Path(__file__).parent / "data"
FILES = sorted(DATA.glob("*.bin"))


def same(ours, theirs):
    return math.isnan(ours) if theirs is None else ours == pytest.approx(theirs, rel=1e-12, abs=1e-18)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_every_real_log(path):
    raw = path.read_bytes()
    log, theirs = decode_log(raw), tool.decode_log(raw)
    assert log.complete and len(log.records) == len(theirs) > 0
    for r, t in zip(log.records, theirs):
        assert (r.start, r.end, r.samples, r.status) == (t["start"] / 10, t["end"] / 10, t["n"], t["status"])
        assert same(r.low, t["min"]) and same(r.average, t["avg"]) and same(r.high, t["max"])
        assert math.isnan(r.average) or r.low <= r.average <= r.high
    assert all(a.end == b.start for a, b in zip(log.records, log.records[1:]))


def test_the_expected_files_are_there():
    assert {p.stem: len(decode_log(p.read_bytes()).records) for p in FILES}.items() >= {
        "log-mv-20-records": 20, "log-ohms-2-records": 2, "log-ohms-232-records": 232,
        "log-ac-millivolts-995-records": 995}.items()


def test_known_values_and_overload():
    first, second = decode_log((DATA / "log-ohms-2-records.bin").read_bytes()).records
    assert (first.low, round(first.average, 3), first.high) == pytest.approx((150.06, 150.089, 150.12))
    assert (first.prefix, first.decimals) == ("", 2)
    assert all(math.isnan(v) for v in (second.low, second.average, second.high))


def test_negative_millivolts():
    records = decode_log((DATA / "log-mv-20-records.bin").read_bytes()).records
    assert min(r.low for r in records) == pytest.approx(-0.00027)
    assert {(r.prefix, r.decimals) for r in records} == {("m", 3)}
    assert min(r.average for r in records) < 0


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_unit_comes_from_the_header(path):
    log = decode_log(path.read_bytes())
    code, name, unit = ((0x04, "Millivolts DC", "V DC") if "-mv-" in path.stem else
                        (0x02, "Millivolts AC", "V AC") if "-ac-millivolts-" in path.stem else (0x09, "Ohms", "Ω"))
    assert (log.code, log.measure.name, log.measure.unit) == (code, name, unit)


def test_an_unknown_code_is_never_guessed():
    raw = bytearray((DATA / "log-ohms-2-records.bin").read_bytes())
    values = decode_log(bytes(raw)).records
    for code in set(range(256)) - {0x02, 0x04, 0x09}:
        raw[5 + 12] = code
        log = decode_log(bytes(raw))
        assert log.code == code and log.measure is None
        assert log.complete and len(log.records) == len(values)      # the numbers can still be shown


def test_the_list_to_choose_from():
    names = [m.name for m in MEASURES]
    assert names[-1] == "Other" and MEASURES[-1].unit == ""
    assert len(set(names)) == len(names) == 12
    assert all(m.unit for m in MEASURES[:-1])


def made(*records, count=None):
    body = b"".join(struct.pack("<IbbIIqIBBI", *r) for r in records)
    return b"0\rQD," + struct.pack("<H", len(records) if count is None else count) + bytes(16) + body


def test_a_very_long_record_keeps_its_average():
    n = 1_000_000                                            # about 8 hours: the sum needs over 32 bits
    log = decode_log(made((0, 2, 0, 15000, 15010, 15005 * n, n, 0x85, 1, 288000)))
    assert log.records[0].average == pytest.approx(150.05)


def test_a_cut_off_download_is_noticed():
    raw = (DATA / "log-ohms-232-records.bin").read_bytes()
    log = decode_log(raw[:1000])
    assert not log.complete and log.expected == 232 and len(log.records) == 30
    assert log.records == decode_log(raw).records[:30]


def test_a_file_saved_with_the_cable_echo():
    raw = FILES[0].read_bytes()
    assert decode_log(b"QD 2\r" + raw) == decode_log(raw)


@pytest.mark.parametrize("raw, says", [
    (b"5\r", "empty"), (b"", "not a Fluke 189 log"), (b"time,elapsed_s\n", "not a Fluke 189 log"),
    (b"1\r", "not a Fluke 189 log"), (b"0\rQD,\x01\x00", "cut short"),
    (made((0, 2, 77, 1, 1, 1, 1, 0x85, 1, 10)), "damaged"),
])
def test_what_is_not_a_log_says_so(raw, says):
    with pytest.raises(ValueError, match=says):
        decode_log(raw)

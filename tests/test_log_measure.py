"""The cursors' math on the meter's own logs, where a record is a lowest, average and highest over some time."""
import math
from pathlib import Path

import numpy as np
import pytest

from meterview.logfile import LogFile
from meterview.measure import (ABOVE, BELOW, BETWEEN, FOUND, NO_REPEAT, OUTSIDE, TOO_FAST, Records, log_flags,
                               log_summary, record_at, records_between)
from test_measure import sample_values

DATA = Path(__file__).parent / "data"
NAN = math.nan


def records(rows, length=1.0, start=0.0) -> Records:
    """Records from (low, average, high), or (low, average, high, seconds, seconds of silence before, samples)."""
    made, t = [], start
    for row in rows:
        low, average, high, lasts, silence, samples = (*row, length, 0, 10)[:6] if len(row) == 3 else row
        t += silence
        made.append((t, t + lasts, low, average, high, samples))
        t += lasts
    return Records(*(np.array(q, dtype=float) for q in zip(*made)))


def flat(*values, **more) -> Records:
    return records([(v, v, v) for v in values], **more)


def logged(values, count) -> Records:
    """What the meter would have logged of readings 0.25 s apart, `count` in each record."""
    v = values.reshape(-1, count)
    return records([(r.min(), r.mean(), r.max()) for r in v], length=count / 4)


@pytest.fixture(scope="module")
def sample():
    return logged(sample_values(), 20)                     # 5 s records


# -- highest, average, lowest ------------------------------------------------
def test_the_sample_as_a_log(sample):
    got = log_summary(sample, 152.5, 517.5)
    assert (got.high, got.low, got.count, got.overloads) == (12.712, 12.416, 74, 0)
    assert round(got.average, 3) == 12.467
    assert got.repeat == FOUND and got.period == pytest.approx(120, abs=0.1)


def test_the_average_counts_every_sample():
    log = records([(1, 1, 1, 10, 0, 300), (4, 4, 4, 1, 0, 100)])
    assert log_summary(log, 0, 11).average == pytest.approx(1.75)


def test_only_records_inside_count():
    log = flat(1, 2, 3, 4, start=100.0)
    assert records_between(log, 101, 103).tolist() == [1, 2]           # touching the edge is not enough
    assert records_between(log, 101.9, 103.1).tolist() == [1, 2, 3]
    assert records_between(log, 101.5, 101.5).tolist() == [1]          # both cursors on one record
    assert records_between(log, 100, 104).tolist() == [0, 1, 2, 3]
    assert records_between(log, 105, 106).tolist() == []
    assert log_summary(log, 105, 106).count == 0


def test_the_record_at_a_moment():
    log = records([(1, 1, 1), (2, 2, 2), (3, 3, 3, 1, 5, 10)], start=50.0)
    assert [record_at(log, t) for t in (49, 50, 50.5, 51.5, 52, 54, 57.5, 58, 59)] == \
        [None, 0, 0, 1, 1, None, 2, 2, None]


def test_overloads_are_counted_and_hide_nothing_that_is_known():
    log = records([(1, 2, 3), (NAN, NAN, NAN), (0.5, NAN, NAN), (1, 2, 3)])
    got = log_summary(log, 0, 4)
    assert (got.high, got.average, got.low, got.count, got.overloads) == (3, 2, 0.5, 2, 2)
    got = log_summary(flat(NAN, NAN), 0, 2)
    assert (got.count, got.overloads, got.repeat) == (0, 2, NO_REPEAT) and math.isnan(got.high)


# -- pattern repeat ----------------------------------------------------------
def test_steps_are_timed_where_one_record_ends_and_the_next_begins():
    """An event ends a record early, so their lengths differ a lot."""
    low, high = (1, 1, 1), (2, 2, 2)
    cycle = [(*low, 40, 0, 9), (*low, 3, 0, 9), (*high, 2, 0, 9), (*high, 25, 0, 9), (*high, 30, 0, 9)]
    got = log_summary(records(cycle * 4), 0, 400)
    assert got.repeat == FOUND and got.period == pytest.approx(100)


def test_a_spike_does_not_hide_the_pattern_of_the_averages(sample):
    high = sample.high.copy()
    high[50] = 40.0
    log = Records(sample.start, sample.end, sample.low, sample.average, high, sample.samples)
    got = log_summary(log, 0, 600)
    assert got.high == 40 and got.repeat == FOUND


def test_patterns_are_never_guessed():
    noise = np.random.default_rng(3).normal(1, 0.01, 400)
    assert log_summary(flat(*noise), 0, 400).repeat != FOUND
    assert log_summary(flat(*[1.0] * 50), 0, 50).repeat == NO_REPEAT
    assert log_summary(flat(*[1, 1, 2] * 30), 0, 90).repeat == TOO_FAST


def test_no_repeat_across_a_gap():
    rows = [(1, 1, 1)] * 10 + [(2, 2, 2)] * 10
    log = records(rows + [(1, 1, 1, 1, 500, 10)] + rows[1:] + rows)
    assert log_summary(log, 0, 2000).repeat == NO_REPEAT


# -- flags -------------------------------------------------------------------
def test_a_record_is_flagged_if_any_part_could_match(sample):
    got = log_flags(sample, 152.5, 517.5, ABOVE, 12.5)
    assert len(got) == 4 and got.start.tolist() == [170, 290, 410, 470]
    assert got.high.tolist()[3] == 12.712
    assert (got.end - got.start).tolist() == [35, 35, 35, 5]           # the spike took 5 s at the most
    assert got.time == 110 and got.measured == 370


def test_outside_keeps_both_sides_and_counts_time_once(sample):
    got = log_flags(sample, 152.5, 517.5, OUTSIDE, 12.45, 12.65)
    assert sorted(got.side.tolist()) == [-1, -1, -1, -1, 1]
    assert got.time == 265 and got.share <= 1
    both = log_flags(records([(0, 5, 10)]), 0, 1, OUTSIDE, 4, 6)
    assert sorted(both.side.tolist()) == [-1, 1] and both.time == 1 and both.share == 1


def test_between_is_any_part_between():
    log = records([(1, 2, 3), (3, 5, 9), (4.5, 4.6, 4.7), (6.1, 7, 8)])
    got = log_flags(log, 0, 4, BETWEEN, 4, 6)
    assert (got.start.tolist(), got.end.tolist()) == ([1], [3])        # 3 to 9 went through it


def test_equal_to_the_level_is_not_past_it():
    log = flat(0.1 + 0.2, 0.3)
    assert len(log_flags(log, 0, 2, ABOVE, 0.3)) == len(log_flags(log, 0, 2, BELOW, 0.1 + 0.2)) == 0


def test_joining_and_gaps():
    log = records([(5, 5, 5, 1, 0, 9), (1, 1, 1, 0.5, 0, 9), (5, 5, 5, 1, 0, 9), (1, 1, 1, 1, 0, 9),
                   (5, 5, 5, 1, 0, 9), (5, 5, 5, 1, 0.5, 9)])
    got = log_flags(log, 0, 10, ABOVE, 3)
    assert got.start.tolist() == [0, 3.5, 5] and got.end.tolist() == [2.5, 4.5, 6]
    assert got.time == 4 and got.measured == 5.5


def test_overloads_when_flagging():
    log = records([(1, 1, 1), (NAN, NAN, NAN), (0, NAN, NAN)])
    got = log_flags(log, 0, 3, BELOW, 0.5)
    assert got.start.tolist() == [2] and got.overloads == 2            # its lowest is known
    assert got.time == 1 and got.measured == 2


# -- a real log --------------------------------------------------------------
def test_a_real_full_memory():
    r = LogFile.open(DATA / "log-ac-millivolts-995-records.bin").log.records
    log = Records(*(np.array([getattr(x, name) for x in r], dtype=float)
                    for name in ("start", "end", "low", "average", "high", "samples")))
    first, last = log.start[0], log.end[-1]
    got = log_summary(log, first, last)
    assert got.count == 995 and got.repeat == NO_REPEAT
    assert (got.high, got.low) == pytest.approx((2.158e-3, 0.48e-3))
    total = sum(x.average * x.samples for x in r) / sum(x.samples for x in r)
    assert got.average == pytest.approx(total)
    spikes = log_flags(log, first, last, ABOVE, 2e-3)
    assert len(spikes) == 1 and spikes.end[0] - spikes.start[0] == pytest.approx(1.0)

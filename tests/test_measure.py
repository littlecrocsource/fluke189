"""The cursors' math, on the sample recording in docs/cursors.md and on awkward ones."""
import math
import time

import numpy as np
import pytest

from meterview import measure
from meterview.data import Series
from meterview.measure import ABOVE, BELOW, BETWEEN, FOUND, NO_REPEAT, OUTSIDE, TOO_FAST, flags, reading_at, summary

NAN = math.nan


def series(values, step=0.25, gaps=(), start=0.0) -> Series:
    """Readings `step` apart. `gaps` maps a reading's number to the silence before it."""
    made, t, gaps = Series(), start, dict(gaps)
    for i, v in enumerate(values):
        t += gaps.get(i, 0.0)
        made.append(t, v, i in gaps)
        t += step
    return made


def sample_values():
    i = np.arange(2400)
    v = np.where((i / 4 + 70) % 120 < 35, 12.581, 12.421)
    v = np.round(v + 0.003 * np.sin(1.7 * i) + 0.002 * np.sin(0.61 * i), 3)
    v[1880] = 12.712
    return v


@pytest.fixture(scope="module")
def sample():
    return series(sample_values())


# -- the values in docs/cursors.md -----------------------------------------
def test_sample_summary(sample):
    got = summary(sample, 150, 520)
    assert (got.high, got.low, got.count, got.overloads) == (12.712, 12.416, 1481, 0)
    assert round(got.average, 3) == 12.467
    assert round(got.peak_to_peak, 3) == 0.296
    assert got.repeat == FOUND
    assert got.period == pytest.approx(120, abs=0.25)
    assert measure.frequency(got.period) * 1000 == pytest.approx(8.33, abs=0.02)
    assert measure.frequency(520 - 150) * 1000 == pytest.approx(2.70, abs=0.005)


def test_sample_readings_at_the_cursors(sample):
    a, b = (sample.v[reading_at(sample, when)] for when in (150, 520))
    assert (a, b, round(b - a, 3)) == (12.426, 12.417, -0.009)


def test_sample_above(sample):
    got = flags(sample, 150, 520, ABOVE, 12.500)
    assert len(got) == 4
    assert got.time == pytest.approx(105.25)               # 1 min 45 s
    assert round(100 * got.share) == 28
    assert got.start.tolist() == [170, 290, 410, 470]
    assert (got.end - got.start).tolist() == [35, 35, 35, 0.25]
    assert got.high.tolist() == [12.586, 12.586, 12.586, 12.712]


@pytest.mark.parametrize("levels", [(12.450, 12.650), (12.650, 12.450)])
def test_sample_outside(sample, levels):
    got = flags(sample, 150, 520, OUTSIDE, *levels)
    assert got.side.tolist() == [-1, -1, -1, -1, 1]
    assert got.start.tolist() == [150, 205, 325, 445, 470]
    assert got.end[3] == 520.25                            # the spike did not split it
    assert got.high[3] < 12.450 and got.low[4] == got.high[4] == 12.712
    assert got.time == pytest.approx(265.25)               # the spike is counted once, not twice
    assert round(100 * got.share) == 72


def test_sample_below_and_between(sample):
    below, between = flags(sample, 150, 520, BELOW, 12.500), flags(sample, 150, 520, BETWEEN, 12.450, 12.650)
    assert len(below) == 4 and set(below.side) == {-1}
    assert len(between) == 3 and set(between.side) == {0}
    assert below.time + flags(sample, 150, 520, ABOVE, 12.500).time == pytest.approx(below.measured)
    assert between.time + flags(sample, 150, 520, OUTSIDE, 12.450, 12.650).time == pytest.approx(between.measured)


# -- gaps and overloads ----------------------------------------------------
def test_a_gap_ends_a_stretch_and_counts_no_time():
    s = series([5.0] * 40, gaps={20: 30.0})
    got = flags(s, 0, 100, ABOVE, 1)
    assert got.start.tolist() == [0, 35] and got.end.tolist() == [5, 40]
    assert got.time == got.measured == 10 and got.share == 1


def test_no_reading_inside_a_gap():
    s = series([1.0, 2, 3, 4], gaps={2: 30.0})             # at 0, 0.25, 30.5 and 30.75
    assert reading_at(s, 0.1) == 0 and reading_at(s, 0.2) == 1
    assert reading_at(s, 0.4) == 1                         # that reading still lasts
    assert reading_at(s, 0.6) is None and reading_at(s, 30.4) is None
    assert reading_at(s, 30.5) == 2
    assert reading_at(s, -1) is None and reading_at(s, 40) is None
    assert reading_at(Series(), 0) is None


def test_overloads_are_counted_apart():
    values = [1.0] * 20 + [9.0] * 4 + [NAN] * 8 + [9.0] * 4 + [1.0] * 20
    s = series(values)
    got = summary(s, 0, 100)
    assert (got.count, got.overloads, got.high, got.low) == (48, 8, 9, 1)
    assert got.average == pytest.approx((40 * 1 + 8 * 9) / 48)
    found = flags(s, 0, 100, ABOVE, 5)
    assert len(found) == 2 and found.time == 2 and found.overloads == 8
    assert found.measured == 12


def test_nothing_but_overloads():
    s = series([NAN] * 10)
    got = summary(s, 0, 100)
    assert (got.count, got.overloads, got.repeat) == (0, 10, NO_REPEAT)
    assert math.isnan(got.high) and math.isnan(got.average) and math.isnan(got.period)
    found = flags(s, 0, 100, OUTSIDE, 1, 2)
    assert len(found) == 0 and found.time == 0 and math.isnan(found.share)
    assert s.v[reading_at(s, 1)] != s.v[reading_at(s, 1)]  # an overload is a reading, not a gap


def test_an_empty_range():
    s = series([1.0] * 10)
    assert summary(s, 50, 60).count == 0
    assert len(flags(s, 50, 60, ABOVE, 0)) == 0
    assert summary(Series(), 0, 1).count == 0 and len(flags(Series(), 0, 1, ABOVE, 0)) == 0


# -- flags -----------------------------------------------------------------
def test_a_noisy_level_right_at_the_threshold():
    """Readings that keep hopping over the level are one stretch, not hundreds."""
    rng = np.random.default_rng(1)
    v = np.r_[np.full(200, 12.4), np.round(12.5 + rng.choice([-0.001, 0, 0.001], 2000), 3), np.full(200, 12.4)]
    s = series(v)
    got = flags(s, 0, 1000, ABOVE, 12.5)
    apart = np.diff(np.flatnonzero(v > 12.5))
    assert len(got) == 1 + np.count_nonzero(apart > 4) < 200
    assert got.time == np.count_nonzero(v > 12.5) / 4      # only what was really above
    assert got.time < (got.end - got.start).sum()
    assert (got.start[1:] - got.end[:-1] >= measure.JOIN).all()


def test_joining_needs_less_than_a_second():
    def times(quiet):
        return len(flags(series([9.0] + [1.0] * quiet + [9.0]), 0, 100, ABOVE, 5))
    assert [times(quiet) for quiet in (1, 3, 4, 5)] == [1, 1, 2, 2]


def test_a_reading_equal_to_the_level_is_not_over_it():
    s = series([0.271 * 1e-3 * 3] * 8)                     # not the same float as 0.813e-3
    for rule in (ABOVE, BELOW):
        assert len(flags(s, 0, 10, rule, 0.813e-3)) == 0
    assert len(flags(s, 0, 10, OUTSIDE, 0.813e-3, 1)) == 0
    assert len(flags(s, 0, 10, BETWEEN, 0.813e-3, 1)) == 1


def test_every_one_reading_spike_is_listed():
    v = np.ones(4000)
    v[::40] = 9
    got = flags(series(v), 0, 1e6, ABOVE, 5)
    assert len(got) == 100 and got.time == 25
    assert set((got.end - got.start).tolist()) == {0.25}


def test_a_reading_lasts_one_interval():
    s = Series()
    for t in (0, 0.25, 0.5, 0.75, 3.2, 3.45, 3.7, 13.7, 23.7, 33.7):       # a late reply, then every 10 s
        s.append(t, 1.0)
    assert measure.lasting(s.t, s.after_gap) == pytest.approx([.25, .25, .25, .25, .25, .25, 10, 10, 10, 10])


def test_a_lone_reading_between_gaps_lasts_like_the_others():
    s = series([1.0] * 5 + [9.0] + [1.0] * 5, gaps={5: 20.0, 6: 20.0})
    assert flags(s, 0, 100, ABOVE, 5).time == 0.25


# -- pattern repeat --------------------------------------------------------
def test_no_pattern():
    """Drift, a flat line, one step and pure noise: none has a frequency to show."""
    rng = np.random.default_rng(2)
    shapes = [np.linspace(1, 2, 2000), np.ones(2000), np.r_[np.ones(500), np.full(500, 2.0)],
              *(rng.normal(size=2000) for _ in range(50))]
    for v in shapes:
        got = summary(series(v), 0, 1e6)
        assert got.repeat != FOUND and math.isnan(got.period)


def test_one_repeat_is_not_enough(sample):
    assert summary(sample, 150, 300).repeat == NO_REPEAT   # two rises, one time between them
    assert summary(sample, 150, 420).repeat == FOUND


def test_uneven_repeats_are_not_a_pattern():
    v = np.zeros(1000)
    for at in (50, 90, 250, 270, 600, 720, 960):
        v[at:at + 8] = 1
    assert summary(series(v), 0, 1e6).repeat == NO_REPEAT


def test_noise_on_the_edges_does_not_add_repeats():
    rng, t = np.random.default_rng(3), np.arange(8000) / 4
    got = summary(series(np.sin(2 * np.pi * t / 100) + rng.normal(0, 0.05, 8000)), 0, 1e6)
    assert got.repeat == FOUND and got.period == pytest.approx(100, rel=0.02)


def test_too_fast_to_measure():
    t = np.arange(4000) / 4
    def repeat(readings):
        return summary(series(np.sin(2 * np.pi * t / (readings / 4) + 0.3)), 0, 1e6)
    assert repeat(3).repeat == TOO_FAST and math.isnan(repeat(3).period)
    assert repeat(5).repeat == FOUND and repeat(5).period == pytest.approx(1.25, rel=0.02)


def test_a_pattern_is_not_measured_across_a_gap_or_an_overload():
    """The cycles lost in the silence must not be read as one long cycle."""
    v = np.tile(np.r_[np.zeros(20), np.ones(20)], 6)
    for at in (90, 170):
        assert summary(series(v, gaps={at: 60.0}), 0, 1e6).period == pytest.approx(10)
    lost = v.copy()
    lost[25:35] = lost[65:75] = lost[105:115] = lost[145:155] = lost[185:195] = lost[225:235] = NAN
    assert summary(series(lost), 0, 1e6).repeat == NO_REPEAT


@pytest.mark.parametrize("size", [1, 7, 100])
def test_working_in_chunks_changes_nothing(monkeypatch, size):
    """Stretches, gaps, overloads and cycles that lie across the edge of a chunk."""
    rng = np.random.default_rng(5)
    v = np.round(np.sin(np.arange(700) / 9) + rng.normal(0, 0.1, 700), 3)
    v[rng.integers(0, 700, 12)] = NAN
    s = series(v, gaps={int(i): 5.0 for i in rng.integers(1, 700, 4)})
    asked = [(ABOVE, 0.5), (BELOW, 0.5), (OUTSIDE, -0.5, 0.6), (BETWEEN, -0.5, 0.6)]
    whole = summary(s, 10, 170), [flags(s, 10, 170, *q) for q in asked]
    monkeypatch.setattr(measure, "CHUNK", size)
    parts = summary(s, 10, 170), [flags(s, 10, 170, *q) for q in asked]
    assert whole[0].repeat == FOUND
    for a, b in [(vars(whole[0]), vars(parts[0])), *((vars(a), vars(b)) for a, b in zip(whole[1], parts[1]))]:
        for key in a:
            assert a[key] == b[key] if isinstance(a[key], str) else np.allclose(a[key], b[key], rtol=1e-12, equal_nan=True), key


# -- size ------------------------------------------------------------------
def test_five_days_of_readings_are_quick():
    n = 5 * 86400 * 4
    s = Series()
    s._t, s._v, s._b, s.n = np.arange(n) / 4, np.random.default_rng(4).normal(size=n), np.zeros(n, dtype=bool), n
    began = time.perf_counter()
    summary(s, 0, n)
    flags(s, 0, n, OUTSIDE, -1, 1)
    assert time.perf_counter() - began < 2                 # about 0.4 s here; the rest is for slow computers

"""The band: lowest, average and highest over a moving window."""
import math

import numpy as np

from meterview.data import Series

SPAN, WINDOW = 600, 10


def series(values, step=0.25, gap_at=None, gap=0.0):
    s = Series()
    for i, v in enumerate(values):
        late = gap_at is not None and i >= gap_at
        s.append(i * step + (gap if late else 0), v, gap=i == gap_at)
    return s


def test_repeated_readings_still_give_the_band_body():
    s = series([1.0 + 0.1 * (i // 8 % 2) for i in range(2400)])      # each value repeats for 2 s
    _, low, _, high = s.thin(0, SPAN, 500)
    assert np.mean(high > low) < 0.7                                 # one column alone: mostly flat
    _, low, avg, high = s.thin(0, SPAN, 500, WINDOW)
    assert np.all(high[5:-5] > low[5:-5])
    assert np.all((low <= avg) & (avg <= high))


def test_a_spike_keeps_its_height_and_stays_thin():
    s = series([9.0 if i == 1200 else -7.0 if i == 1800 else 1.0 for i in range(2400)])
    x, low, _, high = s.thin(0, SPAN, 500, WINDOW)
    assert high.max() == 9.0 and np.sum(high > 1) == 1
    assert low.min() == -7.0 and np.sum(low < 1) == 1
    assert abs(x[high.argmax()] - 300) < 1.3


def test_no_reading_is_ever_outside_the_band():
    v = np.random.default_rng(3).normal(0, 1, 2400)
    s = series(v)
    _, low, _, high = s.thin(0, SPAN, 500)
    _, wide_low, _, wide_high = s.thin(0, SPAN, 500, WINDOW)
    assert np.all(wide_low <= low) and np.all(wide_high >= high)


def test_a_step_stays_steep():
    x, low, avg, high = series([1.0] * 1200 + [2.0] * 1200).thin(0, SPAN, 500, WINDOW)
    assert np.all(high[x < 298] == 1) and np.all(low[x > 302] == 2)
    assert np.all(avg[x < 298] == 1) and np.all(avg[x > 302] == 2)


def test_windows_do_not_reach_across_a_gap():
    s = series([1.0] * 1000 + [2.0] * 1000, gap_at=1000, gap=5)      # shorter than the window
    x, low, avg, high = s.thin(0, 505, 500, WINDOW)
    assert np.isnan(x).sum() == 1
    for q in (low, avg, high):
        assert set(q[x < 251]) == {1.0} and set(q[x > 251]) == {2.0}


def test_overload_stays_blank():
    x, low, avg, high = series([math.nan if 1000 <= i < 1100 else 1.0 for i in range(2400)]).thin(0, SPAN, 500, WINDOW)
    inside = (x > 252) & (x < 273)
    assert inside.any()
    for q in (low, avg, high):
        assert np.isnan(q[inside]).all() and np.nanmax(q) == 1.0


def test_moving_the_view_does_not_change_the_band():
    s = series(np.random.default_rng(4).normal(0, 1, 6000))
    one, two = (np.array(s.thin(a, a + SPAN, 500, WINDOW)) for a in (300, 336))
    same = np.isin(two[0], one[0])
    assert same.sum() > 460
    np.testing.assert_allclose(two[:, same], one[:, np.isin(one[0], two[0])])


def test_empty_and_single_readings():
    assert len(Series().thin(0, SPAN, 500, WINDOW)[0]) == 0
    assert [list(q) for q in series([5.0]).thin(0, SPAN, 500, WINDOW)] == [[0], [5], [5], [5]]

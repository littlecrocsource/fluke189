"""What the cursors measure: always from the readings themselves, without a screen.

docs/cursors.md has the rules. Times are in seconds and values in base units.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .data import Series

JOIN = 1.0                # flagged stretches closer than this many seconds are one
REARM = 0.2               # a crossing counts after going back this part of the peak to peak
ALIKE = 0.2               # repeats this close to the median are alike
FEWEST = 4                # readings in the shortest pattern that can be measured
NEARBY = 50               # readings looked at on each side to tell how long one lasts

FOUND, NO_REPEAT, TOO_FAST = "found", "no repeat", "too fast"
ABOVE, BELOW, OUTSIDE, BETWEEN = "above", "below", "outside", "between"


@dataclass(frozen=True)
class Summary:
    """The readings of a range. NaN where there is nothing to work with."""
    count: int            # readings with a value
    overloads: int        # readings without one: they may be over any threshold
    high: float
    average: float
    low: float
    repeat: str           # FOUND, NO_REPEAT or TOO_FAST
    period: float         # seconds, only when FOUND

    @property
    def peak_to_peak(self) -> float:
        return self.high - self.low


@dataclass(frozen=True)
class Flags:
    """Flagged stretches, oldest first: one entry in every array for each."""
    start: np.ndarray
    end: np.ndarray       # when its last reading was over
    low: np.ndarray
    high: np.ndarray
    side: np.ndarray      # 1 above, -1 below, 0 between
    time: float           # seconds the flagged readings lasted, without what was joined over
    measured: float       # seconds all the readings lasted, without gaps and overloads
    overloads: int

    def __len__(self):
        return len(self.start)

    @property
    def share(self) -> float:
        return self.time / self.measured if self.measured else math.nan


def lasting(t: np.ndarray, after_gap: np.ndarray) -> np.ndarray:
    """How many seconds each reading stands for: until the next one, but never across a gap.

    A reading before a gap, a late reply or the end lasts as long as its neighbors.
    """
    step = np.diff(t)
    step = np.where(after_gap[1:], np.nan, step)
    after, before = np.r_[step, np.nan], np.r_[np.nan, step]
    usual = np.fmax(before, np.r_[after[1:], np.nan])      # two sides, as "Read every" may have changed
    known = step[~np.isnan(step)]
    usual = np.where(np.isnan(usual), np.median(known) if len(known) else 0.0, usual)
    late = np.isnan(after) | ((after > 2 * usual) & (usual > 0))
    return np.where(late, usual, after)


def _range(series: Series, start: float, end: float) -> tuple[int, int]:
    """The readings from start to end, both included."""
    t = series.t
    return int(np.searchsorted(t, start)), int(np.searchsorted(t, end, side="right"))


def _lasting(series: Series, a: int, b: int) -> np.ndarray:
    """lasting() for readings a to b, looking a little past them."""
    first = max(0, a - NEARBY)
    part = slice(first, min(series.n, b + NEARBY))
    return lasting(series.t[part], series.after_gap[part])[a - first: b - first]


def reading_at(series: Series, when: float) -> int | None:
    """The reading nearest to a moment, or None inside a gap or outside the recording."""
    i = series.nearest(when)
    if i is None or when < series.t[0]:
        return None
    k = int(np.searchsorted(series.t, when, side="right"))           # the first reading later than `when`
    if k == series.n or series.after_gap[k]:
        over = series.t[k - 1] + _lasting(series, k - 1, k)[0]
        return k - 1 if when <= over else None
    return i


def frequency(seconds: float) -> float:
    """1 / time, or NaN for no time at all."""
    return 1 / abs(seconds) if seconds else math.nan


def summary(series: Series, start: float, end: float) -> Summary:
    a, b = _range(series, start, end)
    t, v, after_gap = series.t[a:b], series.v[a:b], series.after_gap[a:b]
    good = v[~np.isnan(v)]
    if not len(good):
        return Summary(0, len(v), math.nan, math.nan, math.nan, NO_REPEAT, math.nan)
    low, high = float(good.min()), float(good.max())
    average = min(max(float(good.mean()), low), high)      # rounding can leave a flat signal's average outside it
    return Summary(len(good), len(v) - len(good), high, average, low, *_repeat(t, v, after_gap, low, high))


def _repeat(t, v, after_gap, low, high) -> tuple[str, float]:
    """The median time between rising crossings of the middle, if they come regularly.

    What happened in a gap or an overload is not known, so no repeat is measured across one.
    """
    middle = (low + high) / 2
    if not low < middle < high:
        return NO_REPEAT, math.nan
    state = np.zeros(len(v), dtype=np.int8)
    with np.errstate(invalid="ignore"):
        state[v >= middle] = 1
        state[v <= middle - REARM * (high - low)] = -1
    part = np.cumsum(after_gap | np.isnan(v))              # a new number after every gap and overload
    told = np.flatnonzero(state)
    rise = (state[told[1:]] == 1) & (state[told[:-1]] == -1) & (part[told[1:]] == part[told[:-1]])
    at = told[1:][rise]
    if len(at) < 3:
        return NO_REPEAT, math.nan
    before = at - 1
    when = t[before] + (t[at] - t[before]) * (middle - v[before]) / (v[at] - v[before])
    whole = part[at[1:]] == part[at[:-1]]
    times, readings = np.diff(when)[whole], np.diff(at)[whole]
    if len(times) < 2:
        return NO_REPEAT, math.nan
    period = float(np.median(times))
    alike = np.abs(times - period) <= ALIKE * period
    if 2 * np.count_nonzero(alike) <= len(times):
        return NO_REPEAT, math.nan
    if readings.mean() < FEWEST:
        return TOO_FAST, math.nan
    return FOUND, period


def flags(series: Series, start: float, end: float, rule: str, y1: float, y2: float = math.nan) -> Flags:
    """The stretches from start to end that match a rule. Y1 and Y2 may be either way round."""
    a, b = _range(series, start, end)
    t, v, after_gap = series.t[a:b], series.v[a:b], series.after_gap[a:b]
    lasts = _lasting(series, a, b)
    low, high = {ABOVE: (-math.inf, y1), BELOW: (y1, math.inf)}.get(rule, (min(y1, y2), max(y1, y2)))
    # a reading equal to a level is not over it, even if converting units left them a hair apart
    hair = 1e-9 * max((abs(y) for y in (low, high) if math.isfinite(y)), default=0)
    with np.errstate(invalid="ignore"):
        if rule == BETWEEN:
            sides = [(0, (v >= low - hair) & (v <= high + hair))]
        else:
            sides = [(1, v > high + hair), (-1, v < low - hair)]
    part = np.cumsum(after_gap)
    found = [_stretches(t, v, lasts, part, np.flatnonzero(match), side) for side, match in sides]
    whole = [np.concatenate(q) for q in zip(*found)]
    order = np.argsort(whole[0], kind="stable")
    overload = np.isnan(v)
    return Flags(*(q[order] for q in whole), time=float(sum(lasts[match].sum() for _, match in sides)),
                 measured=float(lasts[~overload].sum()), overloads=int(np.count_nonzero(overload)))


def _stretches(t, v, lasts, part, at, side):
    """Start, end, lowest, highest and side of each stretch of the readings `at`."""
    if not len(at):
        return (np.empty(0),) * 4 + (np.empty(0, dtype=int),)
    before, after = at[:-1], at[1:]
    apart = t[after] - (t[before] + lasts[before])
    split = (part[after] != part[before]) | ((after - before > 1) & (apart >= JOIN))
    first = np.r_[0, np.flatnonzero(split) + 1]
    last = at[np.r_[first[1:], len(at)] - 1]
    return (t[at[first]], t[last] + lasts[last], np.minimum.reduceat(v[at], first),
            np.maximum.reduceat(v[at], first), np.full(len(first), side))

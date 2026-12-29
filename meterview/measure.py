"""What the cursors measure: always from the readings themselves, without a screen.

docs/cursors.md has the rules. Times are in seconds and values in base units.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property

import numpy as np

from .data import CHUNK, Series

JOIN = 1.0                # flagged stretches closer than this many seconds are one
REARM = 0.2               # a crossing counts after going back this part of the peak to peak
ALIKE = 0.2               # repeats this close to the median are alike
FEWEST = 4                # readings in the shortest pattern that can be measured
HOLE = 0.15               # a log's records normally touch; more seconds than this between two is a gap
TOUCH = 1e-3              # seconds that rounding can move the edge of a record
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
    alone = np.isnan(usual)
    if alone.any():                              # between two gaps
        known = step[~np.isnan(step)]
        usual[alone] = np.median(known) if len(known) else 0.0
    late = np.isnan(after) | ((after > 2 * usual) & (usual > 0))
    return np.where(late, usual, after)


def readings_between(series: Series, start: float, end: float) -> tuple[int, int]:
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


def _chunks(a: int, b: int):
    return [(i, min(i + CHUNK, b)) for i in range(a, b, CHUNK)]


def summary(series: Series, start: float, end: float) -> Summary:
    a, b = readings_between(series, start, end)
    count, total, low, high = 0, 0.0, math.inf, -math.inf
    for i, j in _chunks(a, b):
        good = series.v[i:j]
        good = good[~np.isnan(good)]
        if len(good):
            count, total = count + len(good), total + float(good.sum())
            low, high = min(low, float(good.min())), max(high, float(good.max()))
    if not count:
        return Summary(0, b - a, math.nan, math.nan, math.nan, NO_REPEAT, math.nan)
    average = min(max(total / count, low), high)           # rounding can leave a flat signal's average outside it
    return Summary(count, b - a - count, high, average, low, *_repeat(series, a, b, low, high))


def _repeat(series, a, b, low, high, edges=None) -> tuple[str, float]:
    """The median time between rising crossings of the middle, if they come regularly.

    What happened in a gap or an overload is not known, so no repeat is measured across one.
    `edges` is where each value began, when they are not single moments.
    """
    middle, below = (low + high) / 2, (low + high) / 2 - REARM * (high - low)
    if not low < middle < high:
        return NO_REPEAT, math.nan
    turns, breaks = [], 0                                  # where the signal went over the middle, or well under it
    for i, j in _chunks(a, b):
        v = series.v[i:j]
        part = breaks + np.cumsum(series.after_gap[i:j] | np.isnan(v))       # a new number after every gap and overload
        breaks = int(part[-1])
        with np.errstate(invalid="ignore"):
            state = (v >= middle).astype(np.int8) - (v <= below)
        told = np.flatnonzero(state)
        s, p = state[told], part[told]
        new = np.r_[True, (s[1:] != s[:-1]) | (p[1:] != p[:-1])][:len(told)]
        turns.append((told[new] + i, s[new], p[new]))
    told, state, part = (np.concatenate(q) for q in zip(*turns))
    rise = (state[1:] == 1) & (state[:-1] == -1) & (part[1:] == part[:-1])
    at, part = told[1:][rise], part[1:][rise]
    if len(at) < 3:
        return NO_REPEAT, math.nan
    t0, t1, v0, v1 = series.t[at - 1], series.t[at], series.v[at - 1], series.v[at]
    across = (middle - v0) / (v1 - v0)
    if edges is None:
        when = t0 + (t1 - t0) * across
    else:                                                  # a clean step is where one ends and the next begins
        edge = edges[at]
        when = np.where(across < 0.5, t0 + (edge - t0) * 2 * across, edge + (t1 - edge) * (2 * across - 1))
    whole = part[1:] == part[:-1]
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


def _levels(rule: str, y1: float, y2: float) -> tuple[float, float, float]:
    """The bottom and the top of a rule, and how far past them still counts as equal."""
    low, high = {ABOVE: (-math.inf, y1), BELOW: (y1, math.inf)}.get(rule, (min(y1, y2), max(y1, y2)))
    # a reading equal to a level is not over it, even if converting units left them a hair apart
    return low, high, 1e-9 * max((abs(y) for y in (low, high) if math.isfinite(y)), default=0)


def flags(series: Series, start: float, end: float, rule: str, y1: float, y2: float = math.nan) -> Flags:
    """The stretches from start to end that match a rule. Y1 and Y2 may be either way round."""
    low, high, hair = _levels(rule, y1, y2)
    sides = (0,) if rule == BETWEEN else (1, -1)
    found = {side: [] for side in sides}
    breaks, flagged, measured, overloads = 0, 0.0, 0.0, 0
    for i, j in _chunks(*readings_between(series, start, end)):
        t, v, lasts = series.t[i:j], series.v[i:j], _lasting(series, i, j)
        part = breaks + np.cumsum(series.after_gap[i:j])
        breaks = int(part[-1])
        overload = np.isnan(v)
        overloads += int(np.count_nonzero(overload))
        measured += float(lasts[~overload].sum())
        for side in sides:
            with np.errstate(invalid="ignore"):
                match = {0: lambda: (v >= low - hair) & (v <= high + hair),
                         1: lambda: v > high + hair, -1: lambda: v < low - hair}[side]()
            at = np.flatnonzero(match)
            if len(at):
                flagged += float(lasts[at].sum())
                found[side].append(_join(t[at], t[at] + lasts[at], v[at], v[at], at + i, at + i, part[at]))
    rows = [(*_join(*map(np.concatenate, zip(*parts)))[:4], side) for side, parts in found.items() if parts]
    return _flags(rows, flagged, measured, overloads)


def _flags(rows, flagged: float, measured: float, overloads: int) -> Flags:
    """The stretches of every side together, oldest first."""
    if not rows:
        return Flags(*(np.empty(0),) * 4, np.empty(0, dtype=int), 0.0, measured, overloads)
    whole = [np.concatenate(q) for q in zip(*((*row[:4], np.full(len(row[0]), row[4])) for row in rows))]
    order = np.argsort(whole[0], kind="stable")
    return Flags(*(q[order] for q in whole), flagged, measured, overloads)


def _join(start, end, low, high, first, last, part):
    """Pieces of one side, in order, made into whole stretches. Each has its first and last reading's number.

    Pieces are one if their readings follow each other or they are close, but never across a gap.
    """
    split = (part[1:] != part[:-1]) | ((first[1:] - last[:-1] > 1) & (start[1:] - end[:-1] >= JOIN))
    a = np.r_[0, np.flatnonzero(split) + 1]
    z = np.r_[a[1:], len(start)] - 1
    return (start[a], end[z], np.minimum.reduceat(low, a), np.maximum.reduceat(high, a), first[a], last[z], part[a])


# -- the meter's own log -----------------------------------------------------
@dataclass(frozen=True)
class Records:
    """A log's records, in order: each is a lowest, average and highest over some time. NaN is an overload."""
    start: np.ndarray
    end: np.ndarray
    low: np.ndarray
    average: np.ndarray
    high: np.ndarray
    samples: np.ndarray

    @cached_property
    def middle(self) -> np.ndarray:
        return (self.start + self.end) / 2

    @cached_property
    def after_gap(self) -> np.ndarray:
        """True for a record that does not follow right after the one before it."""
        return np.r_[False, self.start[1:] - self.end[:-1] > HOLE][:len(self.start)]


def record_at(log: Records, when: float) -> int | None:
    """The record of a moment, or None where the log has none."""
    away = np.maximum(log.start - when, when - log.end)
    i = int(np.argmin(away))
    if away[i] <= TOUCH:
        return i
    later = np.flatnonzero(log.start > when)
    return None if not len(later) or not later[0] or log.after_gap[later[0]] else i


def records_between(log: Records, start: float, end: float) -> np.ndarray:
    """The records with any part between two moments, by number. Only touching the range is not enough."""
    inside = (log.end > start + TOUCH) & (log.start < end - TOUCH)
    return np.flatnonzero(inside | (log.middle >= start) & (log.middle <= end) | (log.start <= start) & (log.end >= end))


def log_summary(log: Records, start: float, end: float) -> Summary:
    """Highest and lowest from the extremes. The average counts every sample, the pattern uses the averages."""
    pick = records_between(log, start, end)
    low, mean, high = log.low[pick], log.average[pick], log.high[pick]
    over = np.isnan(low) | np.isnan(high)
    known = np.r_[low, high]
    known = known[~np.isnan(known)]
    if not len(known):
        return Summary(0, len(pick), math.nan, math.nan, math.nan, NO_REPEAT, math.nan)
    good = ~np.isnan(mean)
    average, repeat = math.nan, (NO_REPEAT, math.nan)
    if good.any():
        average = float(np.average(mean[good], weights=np.maximum(log.samples[pick][good], 1)))
        part = Series()
        for i, g in zip(pick, log.after_gap[pick]):
            part.append(float(log.middle[i]), float(log.average[i]), bool(g))
        repeat = _repeat(part, 0, len(pick), float(mean[good].min()), float(mean[good].max()), log.start[pick])
    return Summary(len(pick) - int(over.sum()), int(over.sum()), float(known.max()), average, float(known.min()), *repeat)


def log_flags(log: Records, start: float, end: float, rule: str, y1: float, y2: float = math.nan) -> Flags:
    """The stretches of records with any part that could match a rule.

    For how long is not known, so the times are the most it can have been.
    """
    low, high, hair = _levels(rule, y1, y2)
    pick = records_between(log, start, end)
    over = np.isnan(log.low[pick]) | np.isnan(log.high[pick])
    bottom = np.where(np.isnan(log.low), log.high, log.low)[pick]          # of an overload, what is known
    top = np.where(np.isnan(log.high), log.low, log.high)[pick]
    begin, finish, part = log.start[pick], log.end[pick], np.cumsum(log.after_gap)[pick]
    lasts, rows, flagged = finish - begin, [], np.zeros(len(pick), dtype=bool)
    for side in (0,) if rule == BETWEEN else (1, -1):
        with np.errstate(invalid="ignore"):
            match = {0: lambda: (top >= low - hair) & (bottom <= high + hair),
                     1: lambda: top > high + hair, -1: lambda: bottom < low - hair}[side]()
        at = np.flatnonzero(match)
        flagged |= match                                   # one record can be both above and below
        if len(at):
            rows.append((*_join(begin[at], finish[at], bottom[at], top[at], at, at, part[at])[:4], side))
    return _flags(rows, float(lasts[flagged].sum()), float(lasts[~np.isnan(top)].sum()), int(over.sum()))

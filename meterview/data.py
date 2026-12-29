"""Readings in memory, thinning for the plot, and the CSV recorder."""
from __future__ import annotations

import csv
import datetime as dt
import math
from pathlib import Path

import numpy as np

from .meters.base import PREFIX


CHUNK = 50_000            # readings worked on at a time


def number_text(value: float, decimals: int) -> str:
    """A number as the display shows it: a real minus sign, and never a minus on zero."""
    text = f"{value:.{decimals}f}"
    return text.lstrip("-") if float(text) == 0 else text.replace("-", "−")


class Series:
    """Times and values that grow, plus where readings stopped arriving."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.n = 0
        self._t = np.empty(4096)
        self._v = np.empty(4096)
        self._b = np.empty(4096, dtype=bool)
        self.gaps: list[tuple[float, float]] = []

    @property
    def t(self):
        return self._t[: self.n]

    @property
    def v(self):
        return self._v[: self.n]

    @property
    def after_gap(self):
        return self._b[: self.n]

    def append(self, t: float, v: float, gap: bool = False):
        if self.n == len(self._t):
            self._t = np.concatenate([self._t, np.empty(self.n)])
            self._v = np.concatenate([self._v, np.empty(self.n)])
            self._b = np.concatenate([self._b, np.empty(self.n, dtype=bool)])
        if gap and self.n:
            self.gaps.append((float(self._t[self.n - 1]), t))
        self._t[self.n], self._v[self.n], self._b[self.n] = t, v, gap
        self.n += 1

    def frozen(self) -> Series:
        """These readings, as they are now, for another thread. Nothing is copied: old readings never change."""
        made = Series.__new__(Series)
        made.n, made._t, made._v, made._b, made.gaps = self.n, self._t, self._v, self._b, list(self.gaps)
        return made

    def nearest(self, when: float) -> int | None:
        if not self.n:
            return None
        i = int(np.searchsorted(self.t, when))
        if i == self.n or (i and when - self.t[i - 1] < self.t[i] - when):
            i -= 1
        return i

    def thin(self, start: float, end: float, columns: int, window: float = 0.0):
        """Lowest, average and highest reading per plot column.

        With a window, each column looks at that many seconds around it, so the
        band has body even where one column holds only a few equal readings.
        Nothing is dropped: a one-reading spike still sets its column's highest.
        A NaN row is left wherever readings stopped, so no line crosses a gap,
        and no window reaches across one.
        """
        width = max((end - start) / max(1, columns), 1e-6)
        reach = window + width                             # so the edges see whole windows too
        a = max(0, int(np.searchsorted(self.t, start - reach)) - 1)
        b = min(self.n, int(np.searchsorted(self.t, end + reach, side="right")) + 1)
        if a >= b:
            return (np.empty(0),) * 4
        # a part at a time: days of readings do not fit in the processor's fast memory
        parts = [self._columns(slice(i, min(i + CHUNK, b)), width) for i in range(a, b, CHUNK)]
        column, brk, readings, when, count, total, lo, hi = (np.concatenate(q) for q in zip(*parts))
        first = np.flatnonzero(np.r_[True, np.diff(column) > 0])             # a column can lie across two parts
        readings, when, count, total = (np.add.reduceat(q, first) for q in (readings, when, count, total))
        lo, hi = np.fmin.reduceat(lo, first), np.fmax.reduceat(hi, first)
        x = when / readings
        split = np.flatnonzero(brk[first])
        split = split[split > 0]
        with np.errstate(invalid="ignore", divide="ignore"):
            avg = total / count
        if window > 0:
            lo, avg, hi = self._widen(x, lo, hi, total, count, split, window / 2)
        # keep one column past each edge, so the lines run to the edge of the plot
        i = max(0, int(np.searchsorted(x, start)) - 1)
        j = int(np.searchsorted(x, end, side="right")) + 1
        split = split[(split > i) & (split < j)] - i
        return tuple(np.insert(q[i:j], split, np.nan) for q in (x, lo, avg, hi))

    def _columns(self, part: slice, width: float):
        """For each plot column of these readings: number, after a gap or not, and sums and extremes."""
        t, v = self.t[part], self.v[part]
        column = np.floor(t / width).astype(np.int64)      # fixed to the clock: no shimmer
        first = np.flatnonzero(np.r_[True, np.diff(column) > 0])
        good = ~np.isnan(v)
        return (column[first], self.after_gap[part][first], np.diff(np.r_[first, len(t)]), np.add.reduceat(t, first),
                np.add.reduceat(good.astype(float), first), np.add.reduceat(np.where(good, v, 0.0), first),
                np.fmin.reduceat(v, first), np.fmax.reduceat(v, first))

    @staticmethod
    def _widen(x, lo, hi, total, count, split, half):
        """Rest the band on the peaks and dips within `half` seconds of each column.

        The highest is taken over the window, then the lowest of those highs, and
        the other way round for the bottom. The second pass keeps a lone spike as
        thin as it was and a step as steep, and never cuts below a real reading.
        """
        n = len(x)
        edges = np.r_[0, split, n]
        run = np.searchsorted(split, np.arange(n), side="right")       # which side of the gaps
        left = np.maximum(np.searchsorted(x, x - half), edges[run])
        right = np.minimum(np.searchsorted(x, x + half, side="right"), edges[run + 1])
        spans = np.c_[left, right].ravel()                 # reduceat: every other result is a window

        def over(how, q):
            return how.reduceat(np.r_[q, 0.0], spans)[::2]

        blank = count == 0                                 # overload stays blank
        hi = np.where(blank, np.nan, over(np.fmin, over(np.fmax, hi)))
        lo = np.where(blank, np.nan, over(np.fmax, over(np.fmin, lo)))
        with np.errstate(invalid="ignore", divide="ignore"):
            avg = np.where(blank, np.nan, over(np.add, total) / over(np.add, count))
        return lo, np.clip(avg, lo, hi), hi                # beside a step, stay on this side of it


class Stats:
    """Highest, average and lowest since the last reset."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.count, self.total, self.low, self.high = 0, 0.0, math.nan, math.nan

    def add(self, value: float):
        if math.isnan(value):
            return
        self.low = value if self.count == 0 else min(self.low, value)
        self.high = value if self.count == 0 else max(self.high, value)
        self.count += 1
        self.total += value

    @property
    def average(self) -> float:
        return self.total / self.count if self.count else math.nan


class Conversion:
    """'1 mV equals 100 mA': turns a clamp, shunt or probe reading into its real unit."""

    def __init__(self, factor=1.0, unit="", source_prefix="", source_unit=""):
        self.factor, self.unit = factor, unit
        self.source_prefix, self.source_unit = source_prefix, source_unit

    def applies(self, unit: str) -> bool:
        return bool(self.unit) and unit == self.source_unit

    def __call__(self, value):
        return value / PREFIX[self.source_prefix] * self.factor

    @property
    def source_name(self) -> str:
        return self.source_prefix + self.source_unit.split(" ")[0]


class Recorder:
    """Writes each reading as it arrives, so a crash loses nothing already read."""

    HEADER = ["time", "elapsed_s", "value", "unit", "note"]

    def __init__(self, folder: Path, name: str, conversion: Conversion | None = None):
        folder.mkdir(parents=True, exist_ok=True)
        self.started = dt.datetime.now()
        base = folder / f"{name}-live-{self.started:%Y%m%d-%H%M%S}.csv"
        self.path, extra = base, 2
        while self.path.exists():
            self.path = base.with_stem(f"{base.stem}-{extra}")
            extra += 1
        self.conversion = conversion
        self.count = 0
        self._file = open(self.path, "x", newline="", encoding="utf-8")
        self._csv = csv.writer(self._file)
        header = self.HEADER + (["converted", "converted_unit"] if conversion else [])
        self._row(header)

    def _row(self, cells):
        self._csv.writerow(cells)
        self._file.flush()

    def _when(self, t: float):
        stamp = dt.datetime.fromtimestamp(t)
        return [stamp.isoformat(timespec="milliseconds"), f"{t - self.started.timestamp():.3f}"]

    def add(self, t: float, value: float, unit: str):
        text = "OL" if math.isnan(value) else f"{value:.9g}"
        cells = [*self._when(t), text, unit, ""]
        if self.conversion:
            if self.conversion.applies(unit):
                cells += ["OL" if math.isnan(value) else f"{self.conversion(value):.9g}", self.conversion.unit]
            else:
                cells += ["", ""]
        self._row(cells)
        self.count += 1

    def note(self, t: float, text: str):
        """A row with no value: a note, or the start of a gap."""
        self._row([*self._when(t), "", "", text] + (["", ""] if self.conversion else []))

    def close(self):
        self._file.close()

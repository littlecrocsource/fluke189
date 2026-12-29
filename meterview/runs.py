"""Recordings side by side: opening any of them, and measuring how they differ.

A Run is a list of points on its own clock, whatever file it came from. Nothing here
writes to a file.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .data import number_text
from .logfile import LogFile
from .meters.base import MEASURES, PREFIX

BINS = 4000               # the math works on at most this many equal steps
MATCH = 0.6               # correlation from which two shapes count as the same pattern
UNITS = {m.unit for m in MEASURES if m.unit}
SHORT = {u.split(" ")[0] for u in UNITS}
NO_PERCENT = {"°C", "°F", "dBm", "dBV", "%"}         # their zero is not "nothing"
NO_PREFIX = NO_PERCENT | {""}


# -- a recording ---------------------------------------------------------------
@dataclass(eq=False)
class Run:
    name: str
    path: Path
    unit: str                                  # base unit, "" when the file does not say
    x: np.ndarray                              # seconds from its first reading, never going back
    y: np.ndarray                              # value, NaN where there is none
    low: np.ndarray                            # same as y, except in a meter log
    high: np.ndarray
    weight: np.ndarray                         # how many readings each point stands for
    started: float | None = None               # PC time of its first reading
    is_log: bool = False
    overload: bool = False
    notice: str = ""                           # something about the file the person should know
    blanks: list = field(default_factory=list)           # (from, to, why) where there is nothing to draw
    cache: dict = field(default_factory=dict, repr=False)

    @property
    def length(self) -> float:
        return float(self.x[-1])

    @property
    def spacing(self) -> float:
        """The usual time between two readings, or the length of a log's records."""
        steps = np.diff(self.x)
        steps = steps[steps > 1e-6]
        return float(np.median(steps)) if len(steps) else 1.0

    @property
    def resolution(self) -> float:
        """The smallest step between values: the last digit on the meter's display."""
        if "resolution" not in self.cache:
            seen = np.concatenate([self.low, self.high])
            seen = np.unique(seen[np.isfinite(seen)])
            steps = np.diff(seen)
            steps = steps[steps > (np.abs(seen).max() if len(seen) else 0) * 1e-7]
            self.cache["resolution"] = float(steps.min()) if len(steps) else 0.0
        return self.cache["resolution"]

    def overlaps(self, other: Run) -> bool:
        """Were both running at the same time, by the clock?"""
        if self.started is None or other.started is None:
            return False
        return self.started < other.started + other.length and other.started < self.started + self.length


def blank_parts(x, why) -> list:
    """Stretches of points with the same reason for being blank, as (from, to, reason)."""
    found, i = [], 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and why[j + 1] == why[i]:
            j += 1
        if why[i]:
            missing = why[i].startswith("No ")               # one point put in the middle of a hole
            found.append((float(x[max(0, i - missing)]), float(x[min(len(x) - 1, j + 1)]), str(why[i])))
        i = j + 1
    return found


def make_run(name, path, unit, x, y, low=None, high=None, weight=None, why=None, **more) -> Run:
    x, y = np.asarray(x, float), np.asarray(y, float)
    low, high = (y if q is None else np.asarray(q, float) for q in (low, high))
    if np.any(np.diff(x) < 0):
        raise ValueError("Its times go backwards.")
    if np.isfinite(y).sum() < 2 or x[-1] <= x[0]:
        raise ValueError("It has too few readings to compare.")
    if more.get("started") is not None:
        more["started"] += x[0]
    if why is not None:
        more["blanks"] = blank_parts(x - x[0], why)
    return Run(name, path, unit, x - x[0], y, low, high,
               np.ones(len(x)) if weight is None else np.asarray(weight, float), **more)


# -- opening files -------------------------------------------------------------
def run_name(path: Path) -> str:
    """'Run 5-live-20261228-150000' is Run 5, and 'fluke189-live-20261228-150000' is Live Dec 28, 15:00."""
    found = re.fullmatch(r"(.+)-(live|log)-(\d{8}-\d{6})(?:-\d+)?", path.stem)
    if not found:
        return path.stem
    if not re.fullmatch(r"fluke\d+|meter", found[1]):
        return found[1]
    try:
        when = dt.datetime.strptime(found[3], "%Y%m%d-%H%M%S")
    except ValueError:
        return path.stem
    return f"{found[2].capitalize()} {when:%b} {when.day}, {when:%H:%M}"


def load(path: Path) -> Run:
    """Open a live recording, a meter log, or any CSV with a time and a value column."""
    if path.suffix.lower() == ".bin":
        return from_log(LogFile.open(path))
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("This is not a text file.") from None
    first = text.partition("\n")[0]
    comma = max(",;\t", key=first.count)
    try:
        rows = [row for row in csv.reader(text.splitlines(keepends=True), delimiter=comma) if any(row)]
    except csv.Error as error:
        raise ValueError(f"It cannot be read as a CSV: {error}.") from None
    if not rows or len(rows[0]) < 2:
        raise ValueError("It needs a time column and a value column.")
    names = [cell.strip().lower() for cell in rows[0]]
    if {"start_s", "end_s", "min", "max"} <= set(names):
        raw = path.with_suffix(".bin")
        if raw.exists():
            return from_log(LogFile.open(raw))
        return from_log_table(path, names, rows[1:])
    return from_table(path, names, rows, comma)


def from_log(file: LogFile) -> Run:
    records = file.log.records
    unit = file.measure.unit if file.measure else ""
    start, end = (np.array([file.since_start(getattr(r, k)) for r in records]) for k in ("start", "end"))
    low, mean, high = (np.array([getattr(r, k) for r in records]) for k in ("low", "average", "high"))
    notice = "" if file.log.complete else "This log is cut short."
    if not unit:
        notice += f" The log's code 0x{file.log.code:02x} is not known. Open it in Saved log to choose its unit."
    return log_run(file.path, unit, start, end, low, mean, high, [r.samples for r in records],
                   file.started, notice.strip())


def log_run(path, unit, start, end, low, mean, high, samples, started, notice="") -> Run:
    """Each record is a flat step, so two points. A hole between records gets a blank point."""
    holes = 2 * (np.flatnonzero(start[1:] - end[:-1] > 0.15) + 1)
    pair = lambda a, b: np.column_stack([a, b]).ravel()
    middle = (end[:-1] + start[1:])[holes // 2 - 1] / 2
    x = np.insert(pair(start, end), holes, middle)
    y, lo, hi = (np.insert(pair(q, q), holes, np.nan) for q in (mean, low, high))
    weight = np.insert(pair(samples, samples) / 2, holes, 0)
    why = np.where(np.isnan(lo) | np.isnan(hi), "Overload", "").astype(object)
    why[holes + np.arange(len(holes))] = "No record"
    return make_run(run_name(path), path, unit, x, y, lo, hi, weight, why, started=started, is_log=True,
                    overload=bool(np.isnan(low).any() or np.isnan(high).any()), notice=notice)


def number(cell: str, comma: str = ",") -> float:
    """A cell as a number. OL is NaN; anything else that is not a number is a ValueError."""
    cell = cell.strip()
    if cell.upper() in ("OL", "NAN", "INF", "-INF"):
        return math.nan
    return float(cell if comma == "," else cell.replace(",", "."))


def moment(cell: str, comma: str = ",") -> tuple[float, bool]:
    """A time cell as seconds, and whether it is a real clock time."""
    try:
        seconds = number(cell, comma)
        if not math.isfinite(seconds):
            raise ValueError("A time is missing.")
        return seconds, seconds > 5e8                       # seconds since 1970
    except ValueError:
        pass
    if found := re.fullmatch(r"\s*(\d+):(\d\d)(?::(\d\d(?:\.\d+)?))?\s*", cell):
        h, m, s = found.groups()
        return int(h) * 3600 + int(m) * 60 + float(s or 0), False
    return dt.datetime.fromisoformat(cell.strip()).timestamp(), True


def from_log_table(path, names, rows) -> Run:
    """A meter log's CSV whose .bin is gone."""
    at = {name: i for i, name in enumerate(names)}
    mean = at.get("average", at.get("avg"))
    try:
        rows = [r for r in rows if r[at["end_s"]]]          # the others are notes
        cell = lambda r, i: number(r[i]) if r[i] else math.nan
        start, end, low, middle, high = (np.array([cell(r, i) for r in rows]) for i in
                                         (at["start_s"], at["end_s"], at["min"], mean, at["max"]))
        samples = [float(r[at["samples"]]) for r in rows]
        when = rows[0][at.get("start_time", at.get("est_start_time"))]
        started = dt.datetime.fromisoformat(when).timestamp() - start[0] if when else None
        unit = rows[0][at["unit"]] if "unit" in at else ""
    except (IndexError, KeyError, TypeError, ValueError):
        raise ValueError("Its columns look like a meter log, but some cells cannot be read.") from None
    return log_run(path, unit, start, end, low, middle, high, samples, started)


TIME_NAME = re.compile(r"(date|time|elapsed|sec|min|hour|t\b)")
TIME_SCALE = [(r"ms|millisec", 0.001), (r"min", 60), (r"h|hours?", 3600)]


def base_unit(unit: str) -> tuple[float, str]:
    """'mV' is 0.001 V. A unit that is not known is kept as it is."""
    for prefix, scale in PREFIX.items():
        rest = unit[len(prefix):]
        if prefix and unit.startswith(prefix) and (rest in UNITS or rest in SHORT):
            return scale, rest
    return 1.0, unit


def from_table(path, names, rows, comma) -> Run:
    """A live recording, or somebody else's CSV."""
    body = rows[1:]
    try:
        moment(names[0], comma)
        names, body = ["time", "value"] + [""] * (len(names) - 2), rows      # there is no heading
    except ValueError:
        pass
    ours = "elapsed_s" in names and "value" in names
    when = names.index("elapsed_s") if ours else next((i for i, n in enumerate(names) if TIME_NAME.match(n)), 0)

    def has_numbers(i):
        for row in body[:50]:
            if len(row) > i and row[i].strip():
                try:
                    number(row[i], comma)
                    return True
                except ValueError:
                    return False
        return False
    others = [i for i in range(len(names)) if i != when and not TIME_NAME.match(names[i])]
    what = next((i for i in others if re.match("value|reading", names[i])), None)
    if what is None:
        what = next((i for i in others if has_numbers(i)), None)
    if what is None:
        raise ValueError("It needs a time column and a value column.")
    unit_at = names.index("unit") if "unit" in names else None
    note_at = names.index("note") if ours and "note" in names else None

    x, y, units, breaks, clock = [], [], [], [], False
    for line, row in enumerate(body, 1 if body is rows else 2):
        try:
            t, clock = moment(row[when], comma)
            if not row[what].strip():
                if note_at is not None and row[note_at].strip() == "no reading":
                    breaks.append(len(x))                   # the meter went quiet after this reading
                continue
            y.append(number(row[what], comma))
        except (ValueError, IndexError):
            raise ValueError(f"Line {line} cannot be read.") from None
        x.append(t)
        units.append(row[unit_at].strip() if unit_at is not None and len(row) > unit_at else "")
    if len(x) < 2:
        raise ValueError("It has too few readings to compare.")
    x, y, units = np.array(x), np.array(y), np.array(units)
    started = x[0] if clock else None
    if ours and "time" in names:
        try:
            i = next(row for row in body if row[what].strip())
            started = dt.datetime.fromisoformat(i[names.index("time")]).timestamp() - float(i[when])
        except ValueError:
            started = None
    elif clock:
        x, started = x - x[0], x[0]
    else:
        head = re.sub(r"^(elapsed|time|t)[ _]*", "", names[when]).strip("()[] ")
        x = x * next((scale for form, scale in TIME_SCALE if re.fullmatch(form, head)), 1)

    overload = np.isnan(y)
    notice = ""
    unit = Counter(units).most_common(1)[0][0]
    if (strange := units != unit).any():                    # the dial was turned while recording
        y = np.where(strange, np.nan, y)
        notice = f"Only its {unit} part is used. {strange.sum():,} readings in another unit are left out."
    if unit_at is None and (found := re.search(r"[(\[]([^)\]]+)[)\]]", rows[0][what])) and body is not rows:
        unit = found.group(1).strip()
    scale, unit = base_unit(unit)
    if not ours:                                            # nobody marked the gaps: look for them
        steps = np.diff(x)
        breaks = list(np.flatnonzero(steps > max(3.0, 10 * np.median(steps))) + 1)
    why = np.where(strange, "Other unit", np.where(overload, "Overload", "")).astype(object)
    breaks = sorted({b for b in breaks if 0 < b < len(x)})
    if breaks:
        b = np.array(breaks)
        x, y = np.insert(x, b, (x[b - 1] + x[b]) / 2), np.insert(y, b, np.nan)
        why = np.insert(why, b, "No reading")
    return make_run(run_name(path), path, unit, x, y * scale, why=why, started=started,
                    overload=bool((overload & ~strange).any()), notice=notice)


# -- the numbers ---------------------------------------------------------------
@dataclass(frozen=True)
class Measures:
    average: float
    low: float
    high: float
    per_hour: float           # the slope of a straight line through it
    steady: bool              # that slope is lost in the noise, or under 1%
    period: float | None      # seconds after which it repeats


def even(run: Run, step: float) -> np.ndarray:
    """Its average over equal steps of time. NaN where more than half of a step is blank."""
    x, y = run.x, run.y
    width = np.diff(x)
    mean = (y[1:] + y[:-1]) / 2
    good = np.isfinite(mean)
    area = np.r_[0, np.cumsum(np.where(good, mean, 0) * width)]
    known = np.r_[0, np.cumsum(good * width)]
    edges = np.arange(int(np.ceil(run.length / step - 1e-9)) + 1) * step
    area, known = np.diff(np.interp(edges, x, area)), np.diff(np.interp(edges, x, known))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(known > step / 2, area / known, np.nan)


def flatten(v: np.ndarray, step: float) -> tuple[np.ndarray, float, float, float]:
    """Take away the average and the slope. Returns the rest, average, slope per second, middle."""
    t = (np.arange(len(v)) + 0.5) * step
    ok = np.isfinite(v)
    if ok.sum() < 2:
        return v * np.nan, math.nan, 0.0, 0.0
    middle, mean = t[ok].mean(), v[ok].mean()
    slope = ((t[ok] - middle) * (v[ok] - mean)).sum() / ((t[ok] - middle) ** 2).sum()
    return v - mean - slope * (t - middle), float(mean), float(slope), float(middle)


def spread(flat: np.ndarray) -> float:
    return float(np.nanstd(flat)) if np.isfinite(flat).any() else 0.0


def has_pattern(flat: np.ndarray, resolution: float) -> bool:
    """More than noise: it moves much further than it jumps from one step to the next."""
    jumps = np.abs(np.diff(flat))
    jumps = jumps[np.isfinite(jumps)]
    if len(jumps) < 10:
        return False
    return spread(flat) > 3 * max(1.05 * float(np.median(jumps)), resolution / 4)


def match(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Correlation of a with b moved later by each lag. Blank steps are left out of it."""
    size = 1 << (len(a) + len(b)).bit_length()
    fa, fb = np.isfinite(a), np.isfinite(b)
    a, b = np.where(fa, a, 0), np.where(fb, b, 0)
    turn = np.fft.rfft
    A, B, MA, MB, AA, BB = turn(a, size), turn(b, size), turn(fa, size), turn(fb, size), turn(a * a, size), turn(b * b, size)
    lags = np.arange(-(len(b) - 1), len(a))
    sums = lambda p, q: np.fft.irfft(p * np.conj(q), size)[lags]
    n = np.round(sums(MA, MB))
    enough = n >= max(10, 0.4 * min(fa.sum(), fb.sum()))
    n = np.where(enough, n, 1)
    sa, sb = sums(A, MB), sums(MA, B)
    va, vb = sums(AA, MB) - sa * sa / n, sums(MA, BB) - sb * sb / n
    tiny = 1e-6
    good = enough & (va > tiny * (a * a).sum()) & (vb > tiny * (b * b).sum())
    with np.errstate(invalid="ignore", divide="ignore"):
        c = np.where(good, (sums(A, B) - sa * sb / n) / np.sqrt(np.where(good, va * vb, 1)), 0)
    return lags, np.clip(c, -1, 1)


def find_period(flat: np.ndarray, step: float) -> float | None:
    lags, c = match(flat, flat)
    c = c[lags >= 0][: len(flat) // 2 + 1]
    low = np.flatnonzero(c < 0.3)
    if not len(low):
        return None
    c = np.where(np.arange(len(c)) < low[0], 0, c)          # not the peak at zero
    best = c.max()
    if best < MATCH:
        return None
    near = c >= best - 0.05
    first = int(np.argmax(near))
    last = first + int(np.argmin(np.r_[near[first:], False]))
    return float((first + int(np.argmax(c[first:last]))) * step)


def cut(run: Run, start: float, end: float) -> Run | None:
    """The part of a run between two times of its own, or None if there is too little."""
    keep = (run.x >= start) & (run.x <= end)
    try:
        return make_run(run.name, run.path, run.unit, run.x[keep], run.y[keep], run.low[keep], run.high[keep],
                        run.weight[keep], is_log=run.is_log)
    except (ValueError, IndexError):
        return None


def study(run: Run, start: float = -math.inf, end: float = math.inf) -> Measures | None:
    """Average, trend and the rest, for all of a run or a part of it."""
    key = ("study", start, end)
    if key not in run.cache:
        part = run if start <= 0 and end >= run.length else cut(run, start, end)
        if len(run.cache) > 50:                             # the plot was dragged about
            run.cache.clear()
        run.cache[key] = _study(part, run.resolution) if part else None
    return run.cache[key]


def _study(run: Run, resolution: float) -> Measures:
    ok = np.isfinite(run.y)
    average = float((run.y[ok] * run.weight[ok]).sum() / run.weight[ok].sum())
    step = max(run.length / BINS, run.spacing)
    flat, _, slope, _ = flatten(even(run, step), step)
    change = abs(slope) * run.length
    steady = change < max(0.01 * abs(average), 2 * spread(flat), 2 * resolution)
    period = find_period(flat, step) if has_pattern(flat, resolution) else None
    return Measures(average, float(np.nanmin(run.low)), float(np.nanmax(run.high)), slope * 3600, steady, period)


# -- two runs together ---------------------------------------------------------
def base_offset(reference: Run, run: Run) -> float:
    """Where run starts on the reference's clock before anyone shifts it."""
    return run.started - reference.started if run is not reference and run.overlaps(reference) else 0.0


class Pair:
    """How well a run's pattern fits the reference's, at any offset in seconds."""

    def __init__(self, reference: Run, run: Run):
        self.step = max(max(reference.length, run.length) / BINS, reference.spacing, run.spacing)
        a, b = (flatten(even(r, self.step), self.step)[0] for r in (reference, run))
        self.base = base_offset(reference, run)
        self.reach = max(reference.length, run.length) / 2            # how far a shift may go
        self.known = has_pattern(a, reference.resolution) and has_pattern(b, run.resolution)
        if self.known:
            self.lags, self.c = match(a, b)

    def at(self, offset: float) -> float:
        """The match at this offset, 0 to 1."""
        if not self.known:
            return 0.0
        return float(np.clip(np.interp(offset, self.lags * self.step, self.c, 0, 0), 0, 1))

    def best(self) -> float | None:
        """The offset where they fit best, the nearest of equals. None without a clear match."""
        if not self.known:
            return None
        away = np.abs(self.lags * self.step - self.base)
        score = np.where(away <= self.reach, self.c - 0.3 * away / (2 * self.reach), -9)
        i = int(np.argmax(score))
        return float(self.lags[i] * self.step) if score[i] > -9 and self.c[i] > MATCH else None


@dataclass(frozen=True)
class Missed:
    when: float               # seconds on the log's own clock
    value: float
    kind: str                 # "max" or "min"
    more: int                 # how many other peaks were missed too


def only_the_log_saw(log: Run, live: Run) -> Missed | None:
    """The log's furthest peak that a live recording of the same moment does not have."""
    if not log.is_log or live.is_log or log.unit != live.unit or not log.overlaps(live):
        return None
    shift = live.started - log.started
    t, ok = live.x + shift, np.isfinite(live.y)
    seen = np.concatenate([log.low, log.high])
    margin = max(0.1 * float(np.nanmax(seen) - np.nanmin(seen)), 4.5 * log.resolution)
    found = []
    for i in np.flatnonzero(np.isfinite(log.y[:-1]) & (log.y[:-1] == log.y[1:]) & (np.diff(log.x) > 0)):
        a, b = log.x[i], log.x[i + 1]
        first, last = np.searchsorted(t, (a - 1, b + 1))              # the two clocks agree to about a second
        near = live.y[first:last][ok[first:last]]
        inside = np.searchsorted(t, (a, b))
        if inside[0] == inside[1] or not len(near):
            continue                                                  # live was not reading then
        for value, over, kind in ((log.high[i], log.high[i] - near.max(), "max"), (log.low[i], near.min() - log.low[i], "min")):
            found.append((over, float(a + b) / 2, float(value), kind))
    if found:                                                         # a log always sees a little more
        margin = max(margin, 4 * float(np.median([max(f[0], 0) for f in found])))
        found = [f for f in found if f[0] > margin]
    if not found:
        return None
    _, when, value, kind = max(found)
    return Missed(when, value, kind, len(found) - 1)


# -- words ---------------------------------------------------------------------
@dataclass(frozen=True)
class Scale:
    """How to write the values of all runs that share a unit."""
    unit: str = ""
    prefix: str = ""
    decimals: int = 3

    @property
    def name(self) -> str:
        return self.prefix + self.unit if self.unit else "unit not known"

    @property
    def short(self) -> str:
        return self.prefix + (self.unit.split(" ")[0] if self.unit in UNITS else self.unit)

    def number(self, value: float, extra: int = 0) -> str:
        return "-" if math.isnan(value) else number_text(value / PREFIX[self.prefix], self.decimals + extra)

    def text(self, value: float, extra: int = 0) -> str:
        return f"{self.number(value, extra)} {self.short}".strip()

    def signed(self, value: float, extra: int = 0) -> str:
        text = self.text(value, extra)
        return text if text.startswith("−") else "+" + text


def scale_for(runs: list[Run]) -> Scale:
    """One prefix and number of decimals for runs in the same unit."""
    unit = runs[0].unit
    top = max(float(np.nanmax(np.abs(np.r_[r.low, r.high]))) for r in runs)
    prefix = ""
    if unit not in NO_PREFIX:
        prefix = next((p for p, least in (("M", 1), ("k", 1), ("", 0.1), ("m", 0.1), ("u", 0.1), ("n", 0))
                       if top >= least * PREFIX[p]), "") if top > 0 else ""
    fine = [r.resolution for r in runs if r.resolution > 0]
    decimals = math.ceil(-math.log10(min(fine) / PREFIX[prefix]) - 0.05) if fine else 3
    if top > 0:                                             # no more than the meter's five digits
        decimals = min(decimals, 4 - math.floor(math.log10(top / PREFIX[prefix])))
    return Scale(unit, prefix, max(0, min(5, decimals)))

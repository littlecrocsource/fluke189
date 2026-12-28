"""A meter's saved log: the raw .bin, never changed, and the CSV next to it.

The CSV holds what the .bin cannot: clock times, notes, and a unit chosen by the person.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
import os
import tempfile
from pathlib import Path

from .meters import METERS
from .meters.base import Log, Measure

COLUMNS = ["start_time", "end_time", "start_s", "end_s", "min", "average", "max", "unit",
           "samples", "status", "note", "measuring", "meter_code"]


def decode(raw: bytes) -> Log:
    """Decode with whichever driver knows this log."""
    trouble = ValueError("This is not a meter log.")
    for model in METERS:
        try:
            return model.decode_log(raw)
        except ValueError as error:
            trouble = error
    raise trouble


def replace_file(path: Path, write):
    """Write a temporary file beside path, then swap it in, so a failure leaves the old one whole."""
    handle, name = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    try:
        with open(handle, "w", newline="", encoding="utf-8") as file:
            write(file)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(name, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


class LogFile:
    def __init__(self, path: Path, log: Log, started: float | None = None):
        self.path, self.log = path, log
        self.started = started                   # PC time of the first record, None if not known
        self.measure = log.measure               # None: not known, and not chosen yet
        self.notes: list[tuple[float, str]] = []           # seconds from the start, text
        self.foreign_csv = False                 # the CSV next to it is not this log's: leave it alone

    # -- opening and saving ------------------------------------------------
    @classmethod
    def open(cls, path: Path) -> LogFile:
        made = cls(path, decode(path.read_bytes()))
        if not made.log.records:
            raise ValueError("The file has no records in it.")
        if made.csv_path.exists():
            made._read_csv()
        return made

    @classmethod
    def save(cls, folder: Path, name: str, raw: bytes, clock_zero: float | None) -> LogFile:
        """Save a download: first the raw bytes, whatever they are, then the CSV."""
        if len(raw) <= 2:
            decode(raw)                          # empty memory or a refusal: raises, nothing to save
        folder.mkdir(parents=True, exist_ok=True)
        base = folder / f"{name}-log-{dt.datetime.now():%Y%m%d-%H%M%S}.bin"
        path, extra = base, 2
        while path.exists() or path.with_suffix(".csv").exists():
            path = base.with_stem(f"{base.stem}-{extra}")
            extra += 1
        with open(path, "xb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        try:
            log = decode(raw)
            if not log.records:
                raise ValueError("It has no whole records.")
        except ValueError as error:
            raise ValueError(f"{error} What the meter sent was saved as {path.name}.") from None
        started = None
        if clock_zero is not None:
            started = clock_zero + log.records[0].start
            if clock_zero + log.records[-1].end > dt.datetime.now().timestamp() + 2:
                started = None                   # a log from the future: the meter's clock was reset
        made = cls(path, log, started)
        made.write_csv()
        return made

    @property
    def csv_path(self) -> Path:
        return self.path.with_suffix(".csv")

    # -- times -------------------------------------------------------------
    def since_start(self, clock: float) -> float:
        return clock - self.log.records[0].start

    @property
    def length(self) -> float:
        return max(r.end for r in self.log.records) - self.log.records[0].start

    # -- the CSV -----------------------------------------------------------
    def _read_csv(self):
        """Take times, notes and a chosen unit, but only if the rows are this log's rows."""
        try:
            with open(self.csv_path, newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            records = [r for r in rows if r["end_s"]]
            fits = len(records) == len(self.log.records) and all(
                abs(float(row["start_s"]) - self.since_start(r.start)) < 0.06
                and abs(float(row["end_s"]) - self.since_start(r.end)) < 0.06
                for row, r in zip(records, self.log.records))
            if not fits:
                raise ValueError
            started = None
            for row in records:                  # est_start_time: the older fluke189.py
                if when := row.get("start_time") or row.get("est_start_time"):
                    started = dt.datetime.fromisoformat(when).timestamp() - float(row["start_s"])
                    break
            notes = [(float(r["start_s"]), r["note"]) for r in rows if not r["end_s"] and r.get("note")]
            first = records[0]
            chosen = None
            if first.get("measuring") and first.get("unit") and int(first["meter_code"], 16) == self.log.code:
                chosen = Measure(first["measuring"], first["unit"])
        except (KeyError, TypeError, ValueError, OSError, csv.Error):
            self.foreign_csv = True
            return
        self.started, self.notes = started, notes
        self.measure = self.log.measure or chosen          # the log's own code always wins

    def write_csv(self, path: Path | None = None):
        """Write the CSV next to the .bin, or a copy somewhere else."""
        if path is None:
            if self.foreign_csv:
                raise OSError(0, "it belongs to something else. Rename it and try again")
            path = self.csv_path
        replace_file(path, self._write)

    def _when(self, seconds: float) -> str:
        if self.started is None:
            return ""
        return dt.datetime.fromtimestamp(self.started + seconds).isoformat(timespec="milliseconds")

    def _write(self, file):
        number = lambda v: "OL" if math.isnan(v) else f"{v:.9g}"
        same = [self.measure.name if self.measure else "", f"0x{self.log.code:02x}"]
        rows = []
        for r in self.log.records:
            a, b = self.since_start(r.start), self.since_start(r.end)
            rows.append((a, 0, [self._when(a), self._when(b), f"{a:.1f}", f"{b:.1f}", number(r.low),
                                number(r.average), number(r.high), self.measure.unit if self.measure else "",
                                r.samples, f"0x{r.status:02x}", "", *same]))
        for at, text in self.notes:              # a row with no values, like the notes in a recording
            rows.append((at, 1, [self._when(at), "", f"{at:.3f}", "", "", "", "", "", "", "", text, *same]))
        out = csv.writer(file)
        out.writerow(COLUMNS)
        out.writerows(cells for *_, cells in sorted(rows, key=lambda row: row[:2]))

    def _keep(self, name: str, value):
        """Change something and save it, or change nothing."""
        before = getattr(self, name)
        setattr(self, name, value)
        try:
            self.write_csv()
        except BaseException:
            setattr(self, name, before)
            raise

    def add_note(self, seconds: float, text: str):
        self._keep("notes", self.notes + [(seconds, text)])

    def choose(self, measure: Measure):
        """The person says what an unknown code was. It is kept with this file only."""
        if self.log.measure is None:
            self._keep("measure", measure)

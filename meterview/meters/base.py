"""What the app needs to know about any meter."""
from __future__ import annotations

import math
from dataclasses import dataclass

PREFIX = {"n": 1e-9, "u": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "M": 1e6}


@dataclass(frozen=True)
class Reading:
    value: float          # in the base unit: volts, ohms... NaN means overload
    unit: str             # base unit and mode, such as "V DC"
    prefix: str = ""      # what the meter's display is using, such as "m"
    decimals: int = 3     # digits after the point on the meter's display

    @property
    def overload(self) -> bool:
        return math.isnan(self.value)


@dataclass(frozen=True)
class Measure:
    """What a meter was measuring. The unit is a base unit; each record has its own prefix."""
    name: str
    unit: str


# The "Meter was measuring" list. "Other" is last, and the person types its unit.
MEASURES = (
    Measure("Millivolts DC", "V DC"), Measure("Millivolts AC", "V AC"),
    Measure("Volts DC", "V DC"), Measure("Volts AC", "V AC"),
    Measure("Amps DC", "A DC"), Measure("Amps AC", "A AC"),
    Measure("Ohms", "Ω"), Measure("Capacitance", "F"), Measure("Frequency", "Hz"),
    Measure("Temperature °C", "°C"), Measure("Temperature °F", "°F"),
    Measure("Other", ""),
)


def measure(name: str) -> Measure:
    return next(m for m in MEASURES if m.name == name)


@dataclass(frozen=True)
class LogRecord:
    """One line of a meter's own log. NaN means overload."""
    start: float          # seconds on the meter's clock
    end: float
    low: float            # in the base unit, like Reading.value
    average: float
    high: float
    samples: int          # readings the meter took for this record
    prefix: str = ""
    decimals: int = 3
    status: int = 0       # the meter's own code


@dataclass(frozen=True)
class Log:
    """A meter's logging memory, decoded."""
    records: tuple[LogRecord, ...]
    expected: int         # how many records the meter said it has
    ended: bool           # the meter's end mark is there
    code: int             # the meter's own number for what it was measuring
    measure: Measure | None = None       # None when that number is not known: ask, never guess
    capacity: int = 0     # how many records the memory can hold

    @property
    def complete(self) -> bool:
        return self.ended and len(self.records) == self.expected


SETTLING = object()       # read() returns this while the meter is changing function or range


class Meter:
    """One model of meter. Every method only reads; none changes the meter."""

    name = ""
    baud = 9600

    def identify(self, port) -> str | None:
        """The meter's own ID text, or None if this model did not answer."""
        raise NotImplementedError

    def read(self, port) -> Reading | None:
        """The reading on the display now, SETTLING, or None if there was no clean reply."""
        raise NotImplementedError

    def log_clock(self, port) -> float | None:
        """The meter's own clock now, in the seconds its log records use."""
        raise NotImplementedError

    def download(self, port, progress=lambda got, total: None) -> bytes:
        """The raw logging memory, exactly as the meter sent it, or b"" if it did not answer.

        progress is called often with the bytes so far and the bytes to come (0 while
        not known). It may raise to abandon the download.
        """
        raise NotImplementedError

    @staticmethod
    def decode_log(raw: bytes) -> Log:
        """What download() returned, decoded. ValueError says why it cannot be."""
        raise ValueError("This meter's log cannot be read yet.")

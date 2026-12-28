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

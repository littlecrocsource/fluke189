"""Fluke 187 and 189: 9600 baud, commands and replies end in a carriage return."""
from __future__ import annotations

import math
import re
import time

from .base import PREFIX, SETTLING, Meter, Reading

# Unit text from the meter, and what the app shows. The first match wins.
UNITS = [
    ("V AC+DC", "V AC+DC"), ("V DC", "V DC"), ("V AC", "V AC"),
    ("A AC+DC", "A AC+DC"), ("A DC", "A DC"), ("A AC", "A AC"),
    ("Ohms", "Ω"), ("Farads", "F"), ("Deg C", "°C"), ("Deg F", "°F"),
    ("Hz", "Hz"), ("dBV", "dBV"), ("dBm", "dBm"), ("S", "S"), ("%", "%"), ("s", "s"),
]
NUMBER = re.compile(r"\s*([-+]?\d*\.?\d+)\s*(.*?)\s*$")
OVER = re.compile(r"\s*[-+]?\s*(?:out of range\.?|ol\b)\s*(.*?)\s*$", re.I)

# Measured on a real 189 while turning the dial: for up to 0.5 s after the unit
# changes it still sends the previous number, then a false "Out of range".
SETTLE = 0.6
BRIEF_OVERLOAD = 0.5      # a range change also flashes "Out of range" this long


def ask(port, command: bytes) -> bytes | None:
    """Send a command and return the reply after the meter's '0' (accepted)."""
    port.reset_input_buffer()
    port.write(command + b"\r")
    line = port.read_until(b"\r")
    if line.strip() == command:            # our own light reflected back
        line = port.read_until(b"\r")
    if line != b"0\r":
        return None
    reply = port.read_until(b"\r")
    return reply[:-1] if reply.endswith(b"\r") else None


def split_unit(text: str) -> tuple[str, str]:
    """'mV DC' becomes ('m', 'V DC')."""
    for name, shown in UNITS:
        for prefix in PREFIX:
            if text == prefix + name:
                return prefix, shown
    return "", text


def parse(text: str) -> Reading | None:
    """'+0.271 mV DC' becomes 0.000271 V DC, shown with prefix m and 3 decimals."""
    if over := OVER.match(text):
        prefix, unit = split_unit(over.group(1))
        return Reading(math.nan, unit, prefix)
    found = NUMBER.match(text)
    if not found:
        return None
    number, name = found.groups()
    prefix, unit = split_unit(name)
    return Reading(float(number) * PREFIX[prefix], unit, prefix, len(number.partition(".")[2]))


class Fluke189(Meter):
    name = "Fluke 189"
    baud = 9600

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.shown = None                # (prefix, unit) on the display
        self.steady_from = 0.0           # do not trust readings before this
        self.over_since = None
        self.decimals = 3

    def identify(self, port):
        reply = ask(port, b"ID")
        if not reply or not re.match(rb"FLUKE 18[79]\b", reply):
            return None
        return reply.decode("ascii", "replace")

    def read(self, port):
        reply = ask(port, b"QM")
        if not reply or not reply.startswith(b"QM,"):
            return None
        try:
            got = parse(reply[3:].decode("ascii"))
        except UnicodeDecodeError:
            return None
        return self.judge(got) if got else None

    def judge(self, got: Reading):
        """Pass on real readings and hold back what the meter sends while it changes."""
        now = self.clock()
        if (got.prefix, got.unit) != self.shown:
            if self.shown is not None:
                self.steady_from = now + SETTLE
            self.shown, self.over_since = (got.prefix, got.unit), None
        if "OFF" in got.unit or now < self.steady_from:
            return SETTLING
        if not got.overload:
            self.over_since, self.decimals = None, got.decimals
            return got
        if self.over_since is None:
            self.over_since = now
        if now - self.over_since < BRIEF_OVERLOAD:
            return SETTLING
        return Reading(math.nan, got.unit, got.prefix, self.decimals)

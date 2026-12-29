"""Fluke 187 and 189: 9600 baud, commands and replies end in a carriage return."""
from __future__ import annotations

import math
import re
import struct
import time

from .base import PREFIX, SETTLING, Log, LogRecord, Meter, Reading, measure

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

# The logging memory, see docs/protocol.md
LOG_HEADER = 18
# start, decimals, prefix, min, max, sum, samples, status, unknown, end
LOG_RECORD = struct.Struct("<IbbIIqIBBI")
LOG_PREFIX = {-3: "n", -2: "u", -1: "m", 0: "", 1: "k", 2: "M"}
LOG_CODE = 12             # header byte saying what was measured
LOG_MEASURES = {          # only codes seen in a real log whose dial position was known
    0x02: measure("Millivolts AC"),
    0x04: measure("Millivolts DC"),
    0x09: measure("Ohms"),
}
LOG_CAPACITY = 995
LAST_RECORD = 0x80        # this bit of the status marks the end of the log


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


def ask_binary(port, command: bytes, size=lambda reply: 0, progress=lambda got, total: None,
               patience=3.0, quiet=1.5) -> bytes:
    """Send a command and collect a binary reply, status included.

    It ends at size(reply) bytes when that is known, or when the line goes quiet.
    """
    before, port.timeout = port.timeout, 0.2
    try:
        port.reset_input_buffer()
        port.write(command + b"\r")
        raw = reply = b""
        latest = time.monotonic()
        while time.monotonic() - latest < (quiet if reply else patience):
            if chunk := port.read(port.in_waiting or 1):
                raw += chunk
                latest = time.monotonic()
            reply = raw.removeprefix(command + b"\r")            # our own light reflected back
            total = size(reply)
            progress(len(reply), total)
            if total and len(reply) >= total:
                break
        return reply
    finally:
        port.timeout = before


def log_size(reply: bytes) -> int:
    """Length of the whole reply to QD 2, once its record count is here."""
    if reply[:2] in (b"5\r", b"1\r"):
        return 2
    if reply.startswith(b"0\rQD,") and len(reply) >= 7:
        return 5 + LOG_HEADER + LOG_RECORD.size * int.from_bytes(reply[5:7], "little")
    return 0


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


def raw_number(raw: int) -> float:
    """A signed number, or NaN for the 0x70...... codes, which mean overload."""
    return math.nan if raw >> 24 == 0x70 else raw - (raw >> 31 << 32)


def decode_log(reply: bytes) -> Log:
    """The meter's reply to QD 2, or a file holding one. ValueError says what is wrong with it."""
    reply = reply.removeprefix(b"QD 2\r")          # our own light reflected back, in some saved files
    if reply.startswith(b"5\r"):
        raise ValueError("The meter's logging memory is empty.")
    body = reply.removeprefix(b"0\rQD,")
    if len(body) == len(reply):
        raise ValueError("This is not a Fluke 189 log.")
    if len(body) < LOG_HEADER:
        raise ValueError("The log is cut short: not even its header is complete.")
    expected = int.from_bytes(body[:2], "little")
    found = min(expected, (len(body) - LOG_HEADER) // LOG_RECORD.size)
    records = []
    for i in range(found):
        start, decimals, power, low, high, total, samples, status, _, end = LOG_RECORD.unpack_from(
            body, LOG_HEADER + i * LOG_RECORD.size)
        if power not in LOG_PREFIX or not 0 <= decimals <= 9:
            raise ValueError(f"Record {i + 1} of the log is damaged.")
        prefix = LOG_PREFIX[power]
        scale = PREFIX[prefix] / 10 ** decimals
        low, high = raw_number(low), raw_number(high)
        known = samples and not math.isnan(low + high)      # the sum means nothing after an overload
        records.append(LogRecord(start / 10, end / 10, low * scale, total / samples * scale if known else math.nan,
                                 high * scale, samples, prefix, decimals, status))
    return Log(tuple(records), expected, bool(records and records[-1].status & LAST_RECORD),
               body[LOG_CODE], LOG_MEASURES.get(body[LOG_CODE]), LOG_CAPACITY)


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

    def log_clock(self, port):
        reply = ask_binary(port, b"QD 0", patience=1.5, quiet=0.3)
        if not reply.startswith(b"0\rQD,") or len(reply) < 9:
            return None
        return int.from_bytes(reply[5:9], "little") / 10

    def download(self, port, progress=lambda got, total: None):
        return ask_binary(port, b"QD 2", log_size, progress)

    decode_log = staticmethod(decode_log)

    def judge(self, got: Reading):
        """Pass on real readings and hold back what the meter sends while it changes."""
        now = self.clock()
        if (got.prefix, got.unit) != self.shown:
            self.steady_from = now + SETTLE        # also right after connecting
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

"""Talks to the meter in the background and keeps trying if it goes quiet."""
from __future__ import annotations

import os
import threading
import time

import serial
from PySide6.QtCore import QObject, Signal
from serial.tools import list_ports

from .meters import METERS
from .meters.base import SETTLING

SILABS = 0x10C4          # the CP210x chip in the IR dongle


def ports() -> list[str]:
    """USB serial ports, with CP210x dongles first."""
    found = [p for p in list_ports.comports() if p.vid is not None]
    return [p.device for p in sorted(found, key=lambda p: (p.vid != SILABS, p.device))]


def explain(error: Exception, port: str) -> str:
    text = str(error).lower()
    if "permission" in text:
        return f"No permission to use {port}. Run: sudo usermod -aG dialout $USER, then log out and in."
    if "exclusively lock" in text or "busy" in text or "temporarily unavailable" in text:
        return f"Another program is using {port}. Close it and this will connect by itself."
    if "no such file" in text or "could not open" in text:
        return f"{port} is not there. Plug the cable back in and this will connect by itself."
    return f"Lost {port}. Trying again."


class Link(QObject):
    reading = Signal(float, object)        # epoch seconds, Reading
    connected = Signal(str)                # the meter's ID text
    problem = Signal(str)                  # why nothing is arriving

    def __init__(self, parent=None):
        super().__init__(parent)
        self.interval = 0.25
        self.meter = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None

    @property
    def running(self) -> bool:
        return self._thread is not None

    def start(self, port: str):
        self.stop()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(port, self._stop), daemon=True)
        self._thread.start()

    def stop(self):
        if self._thread:
            self._stop.set()
            self._wake.set()
            self._thread.join(5)
            self._thread = None

    def set_interval(self, seconds: float):
        self.interval = seconds
        self._wake.set()

    def _find_meter(self, name: str, stop):
        """Open the port and ask each known model who it is."""
        if not os.path.exists(name) and len(ports()) == 1:
            name = ports()[0]                  # replugged and given a new number
        for model in METERS:
            if stop.is_set():
                return None, None
            port = serial.Serial(name, model.baud, timeout=1, write_timeout=2, exclusive=True)
            meter = model()
            try:
                ident = meter.identify(port)
            except BaseException:
                port.close()
                raise
            if ident:
                self.meter = meter
                self.connected.emit(ident)
                return port, meter
            port.close()
        self.problem.emit("The cable is there, but no meter answered. "
                          "Check that the meter is on and the cable is seated.")
        return None, None

    def _run(self, name: str, stop):
        port = meter = None
        misses, due, latest = 0, time.monotonic(), 0.0
        while not stop.is_set():
            try:
                if port is None:
                    port, meter = self._find_meter(name, stop)
                    if port is None:
                        stop.wait(1)
                        continue
                    misses, due = 0, time.monotonic()
                asked = time.time()
                got = meter.read(port)
            except (OSError, serial.SerialException) as error:   # cable pulled
                if port:
                    port.close()
                port = None
                self.problem.emit(explain(error, name))
                stop.wait(1)
                continue
            if got is SETTLING:                # ask again soon, not next interval
                misses = 0
                stop.wait(0.1)
                continue
            if got:
                misses = 0
                # never step backwards, even if the PC's clock is corrected
                latest = max((asked + time.time()) / 2, latest + 0.001)
                self.reading.emit(latest, got)
            else:
                misses += 1
                if misses == 3:
                    self.problem.emit("Check that the meter is on and the cable is seated.")
                if misses < 3:                 # try again at once, not next interval
                    continue
            due = max(due + self.interval, time.monotonic())
            while not stop.is_set() and (left := due - time.monotonic()) > 0:
                self._wake.clear()
                if self._wake.wait(left):      # the interval was changed
                    due = min(due, time.monotonic() + self.interval)
        if port:
            port.close()

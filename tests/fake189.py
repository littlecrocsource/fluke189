"""A pretend Fluke 189 on a pseudo-terminal, for tests and for trying the app.

  python3 tests/fake189.py        then: ./run.sh --port /tmp/fake189
"""
import math
import os
import pty
import struct
import sys
import threading
import time
import tty
from pathlib import Path

LOG = Path(__file__).parent / "data" / "log-ohms-232-records.bin"


class Fake189:
    def __init__(self, link="/tmp/fake189", delay=0.0):
        self.master, slave = pty.openpty()
        tty.setraw(slave)
        self.link, self.slave, self.delay = link, slave, delay
        self.reply = lambda: "+0.271 mV DC"
        self.silent = False
        self.echo = False                        # a cable that hears its own light
        self.log = LOG.read_bytes()              # the whole reply to QD 2
        self.clock = 18635000.0                  # seconds on the meter's clock: soon after that log
        self.speed = None                        # bytes a second for the log, as slow as the real one: 960
        self.asked = []
        if os.path.islink(link):
            os.unlink(link)
        os.symlink(os.ttyname(slave), link)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        waiting = b""
        while True:
            try:
                waiting += os.read(self.master, 64)
            except OSError:
                return
            while b"\r" in waiting:
                command, waiting = waiting.split(b"\r", 1)
                if self.silent:
                    continue
                self.asked.append(command)
                if self.echo:
                    os.write(self.master, command + b"\r")
                time.sleep(self.delay)
                if command == b"QD 0":
                    os.write(self.master, b"0\rQD," + struct.pack("<I", int(self.clock * 10)) + b"\r")
                    continue
                if command == b"QD 2":
                    for i in range(0, len(self.log), 96):
                        os.write(self.master, self.log[i:i + 96])
                        if self.speed:
                            time.sleep(96 / self.speed)
                    continue
                if command == b"ID":
                    out = "0\rFLUKE 189, V2.02,0000000001\r"
                elif command == b"QM":
                    out = f"0\rQM,{self.reply()}\r"
                else:
                    out = "1\r"
                os.write(self.master, out.encode("ascii"))


def wave():
    t = time.time()
    high = t % 40 < 14
    value = (0.271 if high else 0.1) + 0.003 * math.sin(t * 2.1) + (0.08 if t % 61 < 0.4 else 0)
    return f"{value:+.3f} mV DC"


if __name__ == "__main__":
    fake = Fake189(sys.argv[1] if len(sys.argv) > 1 else "/tmp/fake189", delay=0.2)
    fake.reply, fake.speed = wave, 960
    print(f"Pretend meter on {fake.link}. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass

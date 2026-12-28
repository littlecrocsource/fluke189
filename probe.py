#!/usr/bin/python3
"""Record exactly what the meter sends in each dial position.

  /usr/bin/python3 probe.py [port]        default port: /dev/ttyUSB0

Turn the dial slowly while it runs. It prints each new kind of reply once,
counts the rest, and saves everything to probe.txt. Ctrl+C to finish.
It only asks for readings; it never changes or clears anything in the meter.
"""
import re
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB0"
seen, times = {}, []
good = bad = silent = 0
with serial.Serial(port, 9600, timeout=1) as ser, open("probe.txt", "w") as out:
    def ask(cmd):
        ser.reset_input_buffer()
        t = time.monotonic()
        ser.write(cmd + b"\r")
        raw = ser.read_until(b"\r")
        if raw == b"0\r":
            raw += ser.read_until(b"\r")
        return raw, time.monotonic() - t

    raw, took = ask(b"ID")
    print("ID", raw)
    out.write(f"ID {raw!r}\n")
    print("Turn the dial through every position, about 5 seconds each. Ctrl+C to finish.")
    try:
        while True:
            raw, took = ask(b"QM")
            out.write(f"{time.time():.2f} {took:.3f} {raw!r}\n")
            if not raw:
                silent += 1
            elif raw.startswith(b"0\rQM,") and raw.endswith(b"\r"):
                good += 1
                times.append(took)
            else:
                bad += 1
            kind = re.sub(rb"[-+]?\d*\.?\d+", b"#", raw[2:]) if raw[:2] == b"0\r" else raw
            if kind not in seen:
                seen[kind] = raw
                print(f"{took * 1000:5.0f} ms  {raw!r}")
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
print(f"\n{good} good, {bad} bad, {silent} no answer")
if times:
    times.sort()
    print(f"Reply time: typical {times[len(times) // 2] * 1000:.0f} ms, slowest {times[-1] * 1000:.0f} ms")
print("Saved probe.txt")

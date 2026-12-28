#!/usr/bin/python3
"""Fluke 189 tool.

  ./fluke189.py check              identify the meter and show one reading
  ./fluke189.py live               live plot, every reading saved to CSV
  ./fluke189.py log                download the meter's logging memory to CSV

It talks to the meter directly. The packaged sigrok (libsigrok 0.5.2) prints
Fluke readings rounded to 0.01 V and cannot read the logging memory at all.
"""
import argparse, collections, csv, datetime as dt, glob, math, os, re
import struct, sys, threading, time

BAUD = 9600
PREFIX = {"n": 1e-9, "u": 1e-6, "m": 1e-3, "": 1, "k": 1e3, "M": 1e6}
# unit text from the meter -> what we show; the first match wins
UNITS = [("V AC+DC", "V AC+DC"), ("V DC", "V DC"), ("V AC", "V AC"),
         ("A AC+DC", "A AC+DC"), ("A DC", "A DC"), ("A AC", "A AC"),
         ("Ohms", "Ω"), ("Farads", "F"), ("Deg C", "°C"), ("Deg F", "°F"),
         ("Hz", "Hz"), ("dBV", "dBV"), ("dBm", "dBm"), ("S", "S"), ("%", "%"), ("s", "s")]
PLAIN = {"°C", "°F", "dBV", "dBm", "%"}      # no milli/kilo on these axes


def stamp():
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def find_port(port):
    if port:
        return os.path.realpath(port)
    ports = sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))
    if len(ports) == 1:
        return ports[0]
    if not ports:
        sys.exit("No USB serial port found. Plug in the IR cable, then run: sudo dmesg | tail")
    sys.exit("Several serial ports found: " + ", ".join(ports) +
             "\nPick the Fluke cable with --port (ls -l /dev/serial/by-id helps).")


def open_port(port):
    import serial
    try:
        return serial.Serial(port, BAUD, timeout=1)
    except serial.SerialException as e:
        if "ermission" in str(e):
            sys.exit(f"No permission for {port}. Run setup.sh, then log out and back in.")
        sys.exit(str(e))


def parse_reading(text):
    """'+0.270 mV DC' -> (0.00027, 'V DC'). Overload -> (nan, None)."""
    if "out of range" in text.lower():
        return math.nan, None
    m = re.match(r"\s*([-+]?\d*\.?\d+)\s*(.*?)\s*$", text)
    if not m:
        return None
    for name, shown in UNITS:
        for prefix, scale in PREFIX.items():
            if m.group(2) == prefix + name:
                return float(m.group(1)) * scale, shown
    return float(m.group(1)), m.group(2)


def read_meter(ser):
    """Ask for the displayed reading. None if the meter is busy or silent."""
    ser.reset_input_buffer()
    ser.write(b"QM\r")
    line = ser.read_until(b"\r")
    if line == b"QM\r":                # the cable's own light reflected back
        line = ser.read_until(b"\r")
    if line != b"0\r":
        return None
    text = ser.read_until(b"\r").decode("ascii", "replace").strip()
    return parse_reading(text[3:]) if text.startswith("QM,") else None


def buckets(t, v, n=1500):
    """Thin a long trace but keep each bucket's min and max, so blips survive."""
    if len(t) <= 2 * n:
        return t, v
    step = math.ceil(len(t) / n)
    ot, ov = [], []
    for i in range(0, len(t), step):
        idx = range(i, min(i + step, len(t)))
        good = [j for j in idx if math.isfinite(v[j])]
        if not good:
            ot.append(t[i]); ov.append(math.nan)
            continue
        for j in sorted({min(good, key=v.__getitem__), max(good, key=v.__getitem__)}):
            ot.append(t[j]); ov.append(v[j])
    return ot, ov


def cmd_check(a):
    port = find_port(a.port)
    with open_port(port) as ser:
        ident = query(ser, "ID", 1).decode("ascii", "replace").replace("\r", " ").strip()
        if "FLUKE" not in ident:
            sys.exit(f"No meter answered on {port}. Is it on, and is the IR head seated?")
        print(f"{ident[1:].strip()} on {port}")
        got = read_meter(ser)
        print("Reading:", f"{got[0]:.6g} {got[1] or ''}" if got else "none (try again)")


def cmd_live(a):
    import serial
    port = find_port(a.port)
    out = a.out or f"fluke189-live-{stamp()}.csv"
    first = open_port(port)
    lock, done = threading.Lock(), threading.Event()
    state = {"unit": None, "last": None}
    ts, vs = collections.deque(), collections.deque()      # epoch seconds, value

    def reader():
        ser, t0, due = first, time.monotonic(), time.monotonic()
        with open(out, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["time", "elapsed_s", "value", "unit"])
            while not done.is_set():
                try:
                    if ser is None:
                        ser = serial.Serial(port, BAUD, timeout=1)
                    got = read_meter(ser)
                except (OSError, serial.SerialException):  # cable pulled: keep trying
                    if ser:
                        ser.close()
                    ser = None
                    done.wait(1)
                    continue
                if got:
                    value, unit = got
                    unit = unit or state["unit"] or ""
                    now, mono = time.time(), time.monotonic()
                    w.writerow([dt.datetime.fromtimestamp(now).isoformat(timespec="milliseconds"),
                                f"{mono - t0:.3f}",
                                "OL" if math.isnan(value) else f"{value:.9g}", unit])
                    f.flush()
                    with lock:
                        if unit != state["unit"]:          # function changed: new trace
                            ts.clear(); vs.clear()
                            state["unit"] = unit
                        ts.append(now); vs.append(value)
                        while a.window and now - ts[0] > a.window:
                            ts.popleft(); vs.popleft()
                        state["last"] = mono
                    if a.no_plot:
                        print(f"{mono - t0:10.2f} s  {value:.6g} {unit}")
                due = max(due + a.interval, time.monotonic())
                done.wait(due - time.monotonic())
        if ser:
            ser.close()

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    print(f"Saving to {out}. " + ("Ctrl+C to stop." if a.no_plot else "Close the plot to stop."))
    try:
        if a.no_plot:
            th.join(a.seconds)
        else:
            show_live(a, out, lock, state, ts, vs)
    except KeyboardInterrupt:
        pass
    done.set()
    th.join(3)
    print(f"Saved {out}")
    if state["last"] is None:
        sys.exit("No readings arrived. Try: ./fluke189.py check")


def axis_format(unit):
    from matplotlib.ticker import EngFormatter, ScalarFormatter
    return ScalarFormatter(useOffset=False) if unit in PLAIN else EngFormatter(unit=unit.split(" ")[0])


def show_live(a, out, lock, state, ts, vs):
    import matplotlib.pyplot as plt
    import matplotlib.dates as md
    from matplotlib.ticker import EngFormatter
    fig, ax = plt.subplots(figsize=(11, 5.5))
    line, = ax.plot([], [], lw=1.2)
    ax.xaxis_date()
    loc = md.AutoDateLocator()
    ax.xaxis.set_major_locator(loc)
    ax.xaxis.set_major_formatter(md.ConciseDateFormatter(loc))
    ax.grid(alpha=.3)
    began, shown = time.monotonic(), [None]
    offset = dt.datetime.now().astimezone().utcoffset().total_seconds()

    def redraw():
        with lock:
            t, v, unit, last = list(ts), list(vs), state["unit"], state["last"]
        quiet = time.monotonic() - (last or began)
        if quiet > 3:
            ax.set_title(f"No reading for {quiet:.0f} s (meter off, or IR head moved?)")
        elif not v:
            ax.set_title("Waiting for the meter...")
        elif math.isnan(v[-1]):
            ax.set_title("OL")
        else:
            ax.set_title(f"{v[-1]:g} {unit}" if unit in PLAIN else EngFormatter(unit=unit)(v[-1]))
        if v:
            if unit != shown[0]:
                ax.set_ylabel(unit)
                ax.yaxis.set_major_formatter(axis_format(unit))
                shown[0] = unit
            t, v = buckets(t, v)
            line.set_data([(x + offset) / 86400 for x in t], v)
            ax.relim(); ax.autoscale_view()
        fig.canvas.draw_idle()

    timer = fig.canvas.new_timer(interval=500)
    timer.add_callback(redraw)
    timer.start()
    if a.seconds:
        stop = fig.canvas.new_timer(interval=int(a.seconds * 1000))
        stop.add_callback(lambda: (fig.savefig(os.path.splitext(out)[0] + ".png"), plt.close(fig)))
        stop.start()
    plt.show()


def query(ser, cmd, idle=1.5):
    """Send a command, collect the binary reply until the line goes quiet."""
    ser.timeout = 0.2
    ser.reset_input_buffer()
    ser.write(cmd.encode() + b"\r")
    buf, last = b"", time.monotonic()
    while time.monotonic() - last < idle:
        chunk = ser.read(ser.in_waiting or 1)
        if chunk:
            buf += chunk
            last = time.monotonic()
    ser.timeout = 1
    return buf.removeprefix(cmd.encode() + b"\r")      # the cable's own light reflected back


def number(raw):
    """Signed value, or None for the 0x70...... 'unused / overload' codes."""
    return None if (raw >> 24) & 0xFF == 0x70 else struct.unpack("<i", struct.pack("<I", raw))[0]


def decode_log(reply):
    reply = reply.removeprefix(b"QD 2\r")              # an echo, in files saved before this was handled
    if reply[:2] == b"5\r":
        sys.exit("The meter says its logging memory is empty.")
    if not reply.startswith(b"0\rQD,"):
        sys.exit(f"Unexpected reply: {reply[:20]!r}")
    body = reply[5:]
    count, extra = divmod(len(body) - 18, 32)
    if len(body) < 18 or extra > 2:
        print(f"Warning: reply length {len(body)} is not a whole number of records; "
              "the transfer may be cut short. Try again.", file=sys.stderr)
    rows = []
    for i in range(max(count, 0)):
        start, dec, pre, lo, hi, total, _, n, status, _, end = struct.unpack_from(
            "<IbbIIiiIBBI", body, 18 + 32 * i)
        scale = 10.0 ** -dec * 1000.0 ** pre
        lo, hi = number(lo), number(hi)
        rows.append(dict(start=start, end=end, status=status, n=n,
                         min=None if lo is None else lo * scale,
                         max=None if hi is None else hi * scale,
                         avg=total / n * scale if n and lo is not None and hi is not None else None))
    if rows and rows[-1]["status"] != 0x85:
        print("Warning: no end-of-log marker on the last record; the transfer may be cut short.",
              file=sys.stderr)
    return rows


def cmd_log(a):
    base = a.out[:-4] if a.out and a.out.endswith(".csv") else a.out or f"fluke189-log-{stamp()}"
    clock = None
    if a.raw:
        reply = open(a.raw, "rb").read()
    else:
        with open_port(find_port(a.port)) as ser:
            ident = query(ser, "ID", 1).decode("ascii", "replace").replace("\r", " ").strip()
            if "FLUKE" not in ident:
                sys.exit(f"No meter answered (got {ident!r}).")
            print("Meter:", ident)
            if "189" not in ident:
                sys.exit("This log format is only known for the 189.")
            now = query(ser, "QD 0", 1)
            if now.startswith(b"0\rQD,") and len(now) >= 9:
                clock = (dt.datetime.now(), struct.unpack_from("<I", now, 5)[0])
            print("Downloading log memory...")
            reply = query(ser, "QD 2")
        if len(reply) > 5:
            open(base + ".bin", "wb").write(reply)
    rows = decode_log(reply)
    if not rows:
        sys.exit("No log records found.")
    first = rows[0]["start"]
    if any(b["start"] < a_["start"] for a_, b in zip(rows, rows[1:])):
        print("Warning: record times go backwards; treat the times with care.", file=sys.stderr)
    num = lambda x: "" if x is None else f"{x:.9g}"
    with open(base + ".csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["est_start_time", "start_s", "end_s", "min", "avg", "max", "samples", "status"])
        for r in rows:
            est = ""
            if clock and clock[1] >= r["start"]:
                est = (clock[0] - dt.timedelta(seconds=(clock[1] - r["start"]) / 10)
                       ).isoformat(sep=" ", timespec="seconds")
            w.writerow([est, (r["start"] - first) / 10, (r["end"] - first) / 10,
                        num(r["min"]), num(r["avg"]), num(r["max"]), r["n"], f"0x{r['status']:02x}"])
    print(f"{len(rows)} records saved to {base}.csv")
    if a.no_plot:
        return
    import matplotlib.pyplot as plt
    nan = lambda x: math.nan if x is None else x
    t = [(r["start"] - first) / 600 for r in rows]
    fig, ax = plt.subplots(figsize=(11, 5.5))
    ax.fill_between(t, [nan(r["min"]) for r in rows], [nan(r["max"]) for r in rows],
                    step="post", alpha=.3, label="min to max")
    ax.step(t, [nan(r["avg"]) for r in rows], where="post", lw=1.2, label="average")
    ax.set_xlabel("Minutes from first record")
    ax.yaxis.set_major_formatter(axis_format(a.unit))
    ax.grid(alpha=.3); ax.legend()
    fig.savefig(base + ".png", dpi=130)
    plt.show()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("check", cmd_check), ("live", cmd_live), ("log", cmd_log)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--port", help="serial port, e.g. /dev/ttyUSB0 (default: the only one present)")
        if name != "check":
            s.add_argument("--out", help="CSV file name")
            s.add_argument("--no-plot", action="store_true", help="save data without a window")
        if name == "live":
            s.add_argument("--window", type=float, help="show only the last N seconds (CSV keeps all)")
            s.add_argument("--interval", type=float, default=0.2, help="seconds between readings (default 0.2)")
            s.add_argument("--seconds", type=float, help="stop after N seconds and save a PNG of the plot")
        if name == "log":
            s.add_argument("--unit", default="", help="axis unit, e.g. V")
            s.add_argument("--raw", help="decode a saved .bin instead of reading the meter")
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()

# Meter trends

Reads a Fluke 189 (or 187) over the IR port, plots it live and records it to CSV.
It only reads. It never changes a setting or clears the meter's memory.

    ./run.sh                            # finds the cable by itself
    ./run.sh --port /dev/ttyUSB1        # or name it
    ./run.sh --folder ~/somewhere       # recordings go to ./recordings otherwise

The first run downloads its libraries into `.venv` and needs the internet.

## Recordings

One row per reading, written as it arrives:

    time, elapsed_s, value, unit, note [, converted, converted_unit]

Values are in base units (volts, not millivolts). `OL` is an overload. A row with
no value is a note, or `no reading` where the meter stopped answering.

## Cursors

Press Cursors on Live or Saved log. X1 and X2 mark time, Y1 and Y2 mark a level: drag a line, click the
plot, use the arrow keys (Shift for bigger steps) or type a level. Below the plot are the
time between, frequency, highest, average, lowest and how often a pattern repeats. "Flag
readings" shades and lists every stretch above, below, outside or between the levels.

A saved log has a lowest, average and highest for each record, not every reading. A record
is flagged if any part of it could match, so its times say "up to".

## The meter's own log

Saved log downloads the meter's memory, or opens a `.bin` saved earlier. Each download is
two files in the same folder: the `.bin`, exactly as the meter sent it, and a CSV with one
row per record:

    start_time, end_time, start_s, end_s, min, average, max, unit, samples, status, note, measuring, meter_code

Keep the two together. The clock times, your notes and a unit you chose are only in the
CSV. A row with no values is a note.

## Comparing

Compare lays recordings over each other: live recordings, meter logs, or any CSV with a
time column and a value column. It only reads them; shifting a line changes no file.

## Files

| File | What it does |
|---|---|
| `meterview/meters/` | One file per meter. The 289 goes here later. |
| `meterview/link.py` | Talks to the meter in the background and reconnects |
| `meterview/data.py` | Readings in memory, plot thinning, CSV |
| `meterview/logfile.py` | A saved log: the `.bin` and its CSV |
| `meterview/runs.py` | Opens any recording and compares them |
| `meterview/measure.py` | What the cursors measure |
| `meterview/cursors.py`, `panel.py`, `measuring.py` | The cursor lines; the measurements and the flagged list; what Live and Saved log share of them |
| `meterview/plot.py`, `live.py`, `saved.py`, `compare.py`, `app.py` | Plot, the three screens, window |
| `probe.py` | Shows the meter's raw replies in a terminal |
| `docs/` | The meter's protocol and the approved design |
| `hardware/` | The IR cable's board layout |
| `fluke189.py` | Older command-line tool: check, live, download the log |
| `tests/` | `.venv/bin/pip install pytest`, then `.venv/bin/python -m pytest` |

No meter at hand? `python3 tests/fake189.py`, then `./run.sh --port /tmp/fake189`.

## Built so far

1. Live: works on a real 189, cursors and measurements too
2. Saved log (the meter's own memory): works on a real 189. Its cursors are new.
3. Compare

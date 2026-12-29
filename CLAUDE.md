# Meter trends

A Linux desktop app (Python, PySide6, pyqtgraph) that records, plots and compares
readings from a Fluke 189 over a home-made IR cable. It must stay general purpose:
any function, any recording, not built around one measurement problem.

    ./run.sh                                   # start it
    python3 tests/fake189.py                   # pretend meter, then:
    ./run.sh --port /tmp/fake189
    .venv/bin/pip install pytest               # once
    QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q

Read `docs/protocol.md` before touching anything that talks to the meter.
Read `docs/cursors.md` before touching the cursors or measurements.
`docs/mockup/*.png` is the approved design. The `.dc.html` files next to it are for
reading (exact colors, sample math such as auto-align); they do not run on their own.

## Rules

- Get a mockup approved before writing code for a new screen or a new layout.
  Live, Saved log and Compare are approved as drawn.
- The app only reads. Never send a command that changes the meter or clears its memory.
- Never hide lost data: gaps stay blank and labeled, spikes survive thinning.
- Never run git commands, not even `git status`: they can leave a lock that blocks the owner. He runs them. End each piece of work with a commit message and its files.
- With every proposed commit message, give the exact `git add <files>`, new files included.
- If the owner says something is not done, believe him over the commit log. Check it
  against the design and the tests.
- Only one program can hold the serial port. Close the app before running `probe.py`.

## Layout

- `meterview/meters/`: one driver per meter behind `base.Meter`. The 289 comes later
  as its own file plus an entry in `METERS`.
- `meterview/link.py`: background reader, reconnects by itself, emits Qt signals.
- `meterview/data.py`: `Series` (memory, gaps, thinning), `Stats`, `Conversion`, `Recorder`.
- `meterview/logfile.py`: a saved log's `.bin` and the CSV next to it.
- `meterview/runs.py`: opens any recording and does the comparing, without a screen.
- `meterview/measure.py`: the cursors' math, without a screen. Works in chunks, as `thin()`
  does: numpy steps over days of readings at once make the screen stutter.
- `meterview/cursors.py`: the X1, X2, Y1 and Y2 lines on a plot.
- `meterview/panel.py`: the measurements under the plot, the flagged list, and the worker
  that measures long ranges in the background.
- `meterview/measuring.py`: `CursorPage`, what Live and Saved log share: the cursor row, typed
  levels and filling in the panel. Each screen says what its data is.
- `meterview/plot.py`, `live.py`, `saved.py`, `compare.py`, `app.py`, `theme.py`: plot,
  the three screens, window, colors. `widgets.py`: small pieces they share.
- `fluke189.py`: the older command-line tool. Its `decode_log` is correct on real logs.
- `hardware/`: perfboard layout for the IR cable. Working values: 150 ohm for the LED,
  two 10k in parallel for the pull-up. Being finished separately.

In a QWidget subclass, do not name a method or attribute `event` or `style`: Qt uses them.

## Status

1. Live: works on the real meter (Dec 28, 2026), cursors, measurements and flags too (Dec 29).
2. Saved log: works on the real meter (Dec 28, 2026). Cursors, measurements and flags are
   built and tested on real logs (Dec 29), not yet tried by the owner.
3. Compare: built and tested on sample data and saved recordings. Not yet tried by the owner.

## Saved log, as agreed with the owner

- The `.bin` is never changed. The CSV next to it holds clock times, notes and a chosen
  unit, and is replaced through a temporary file. A CSV that does not match is left alone.
- The unit comes from the log's code (header byte 12). An unknown code is shown and asked,
  never guessed, and the choice is kept for that file only. Once the owner confirms a
  code, add it to `LOG_MEASURES` in the driver and to `docs/protocol.md`.
- A known unit cannot be changed on the screen.
- With Cursors on, a click moves the selected cursor instead of holding a record. The rest is
  in `docs/cursors.md`.
- "Lines" on both screens is what the mockups call "3 lines".

## Compare, as agreed with the owner

- A log is its average with a faint band in the same color. "Only the meter caught this"
  marks a log's furthest peak that a live recording of the same moment does not have.
- Recordings that overlap the reference by the clock are placed by it; all others start
  at 0. "No shift" goes back to that. Shifts are never saved.
- One other unit gets a scale on the right, in As measured only.
- × takes a recording off the list, never off the disk. The list starts empty.
- Compare never writes to a file it opened.
- Under 10 minutes the trend column shows the change itself, not a rate per hour.

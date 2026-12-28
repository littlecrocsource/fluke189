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
- `meterview/plot.py`, `live.py`, `app.py`, `theme.py`: plot, Live screen, window, colors.
- `fluke189.py`: the older command-line tool. Its `decode_log` is correct on real logs.
- `hardware/`: perfboard layout for the IR cable. Working values: 150 ohm for the LED,
  two 10k in parallel for the pull-up. Being finished separately.

In a QWidget subclass, do not name a method or attribute `event` or `style`: Qt uses them.

## Status

1. Live: works on the real meter (Dec 28, 2026)
2. Saved log: next, not started
3. Compare: not started

## Fix first, from the first real test of Live

1. **Notes cover the plot.** Show a small marker at the top of the note's line and the
   text only on hover.
2. **Band and 3 lines do not look like the mockup unless zoomed in.** Each column covers
   about 1 s, or 4 readings, and the meter often repeats a value, so lowest equals
   highest and the band has no height. Take lowest, average and highest over a wider
   moving window, about 1/60 of the time shown, so the band has body at every zoom.
   One-reading spikes must still reach their full height. Compare with
   `docs/mockup/live.png` and `live-3-lines.png`.
3. **"No reading" labels overlap** each other and the unit at the top left. Skip or
   merge the ones that do not fit.
4. **"−0.00"** should read "0.00".
5. **The first reading after connecting is trusted at once.** One session began with
   -0.00 ohm, which stayed as the minimum and stretched the axis. Let the first reading
   settle like a function change (`Fluke189.judge`, when `shown` is None).
6. The saved file's name wraps badly in the side panel.

## Then: Saved log

Move the decoder into the 189 driver, test it on `tests/data/*.bin`, and build the
screen in `docs/mockup/saved-log.png`: download or open a file, lowest-average-highest
band, live recording and an earlier recording laid over it, shift and auto-align.
Always save the raw download next to the CSV. For Compare, see `docs/mockup/compare.png`.

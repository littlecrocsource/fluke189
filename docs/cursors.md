# Cursors and measurements

Approved Dec 29, 2026. Pictures: `docs/mockup/live-cursors.png` and
`live-cursors-two-levels.png`. Sample math: `docs/mockup/source/LiveCursors.dc.html`.
It replaces the A and B cursors. Live and Saved log have them. Where the pictures and this
page differ, follow this page.

## Cursors

- X1 and X2 mark time, Y1 and Y2 mark a level. Each has its own on/off button.
- "Cursors" shows or hides the cursor row, the lines and the measurements together.
- Drag a line, or click the plot to move the selected cursor there. Arrow keys nudge it.
  Dragging the plot, double-click to follow, and clicking a note keep working as they do
  now; a double-click never moves a cursor.
- Y1 and Y2 can also be typed. A wrong entry is marked and changes nothing.
- Turning a cursor on puts it inside the time and values shown.
- X cursors stay on their moment while the plot scrolls. With the axis on auto, the
  Y cursors stay in view.
- Levels follow Converted. A change of function turns Y1 and Y2 off.
- Cursors are not saved. Compare does not get them.

## Measurements

Always from the readings themselves, never from the thinned plot columns.

| On | Shown |
|---|---|
| X1 or X2 | reading and time there; "No reading" inside a gap |
| X1 and X2 | time between, frequency (1 / time), change |
| any | highest, average, lowest, peak to peak, pattern repeat |
| Y1 and Y2 | difference |
| a flag rule | how many times, total time, share of the time |

Everything covers X1 to X2 when both are on, otherwise the time shown. The heading says
which. What cannot be worked out says what it needs, such as "Needs X1 and X2".

**Pattern repeat.** Time between rising crossings of the middle of the highest and lowest.
A crossing only counts after going back past 20% of the peak to peak, so noise is ignored.
Use the median. Show it only with at least two repeats, most of them within 20% of the
median. Otherwise say "No repeat found". If it is shorter than 4 readings, say "Too fast
to measure". Never guess a frequency.
No repeat is measured across a gap or an overload. A lone tall spike moves the middle and
can hide a pattern: put X1 and X2 around a part without it.

**Flags.** Off, above Y1, below Y1, outside Y1 and Y2, between Y1 and Y2. Flagged
stretches are shaded and listed in their own tab with start, how long, and the peak.

- Stretches less than 1 second apart are joined, if they are on the same side.
- With "outside", above and below are separate stretches and the list says which. A
  spike over the top must not disappear into a long stretch under the bottom.
- "Lasted" is start to finish, like the shading, joined dips included. The total time and
  the share count only the readings that really match, so rows can add up to more.
- One flagged reading lasts one reading interval. One-reading spikes are always listed.
- A gap ends a stretch. Gaps and overloads count toward no time and no average. If the
  range has overloads, say how many, because they may be over the threshold.

## Test values

One reading every 0.25 s for 600 s. `p = (t + 70) % 120`. The value is 12.581 when
p < 35, otherwise 12.421, plus `0.003 sin(1.7 i) + 0.002 sin(0.61 i)`, rounded to 3
decimals. Reading 1880 is 12.712.

X1 at 150 s, X2 at 520 s: highest 12.712, average 12.467, lowest 12.416, peak to peak
0.296, time between 6 min 10 s, frequency 2.70 mHz, repeats every 2 min 00 s (8.33 mHz).

- Above Y1 = 12.500: 4 times, 1 min 45 s, 28%.
- Outside 12.450 and 12.650: 5 times, 4 below and 1 above. The spike at 470 s must not
  split the stretch below it in two.

## Saved log

The same row and panel. A log record is a lowest, average and highest over some time, not
one reading, so:

- Highest and lowest come from the records' extremes; the average is weighted by samples.
- A record is flagged if any part of it could match. Its true time over the threshold is
  not known, so show "up to".

Agreed with the owner, Dec 29, 2026:

- With Cursors on, a click moves the selected cursor and holds no record. A record already
  held stays held. To hold one for a note, turn Cursors off or have no cursor selected.
- The flagged list is under the measurements, only while a rule is chosen. No tabs.
- X1 and X2 show the record's average ("Avg 0.578 mV at ..."). Change is between averages.

And how the rest follows from the rules above:

- X cursors rest on the middle of a record, as the held line and the notes do. A record
  counts if any part of it is in the range.
- The pattern comes from the averages, with the middle of the averages, so a spike in a
  record's highest does not hide it. A step is timed at the edge between two records.
- With "outside", one record can be both above and below. Its time counts once.
- An overload record counts for what is known of it: its lowest may still be the lowest.
- Another log turns X1 and X2 off, and Y1 and Y2 too unless it is the same function.

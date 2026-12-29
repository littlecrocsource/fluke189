# Fluke 189 over the IR port

Checked on a real 189 (firmware V2.02), December 2026. 9600 baud, 8N1. Commands
end in `\r`. Replies start with `0\r` (accepted), `1\r` (refused) or `5\r` (no data).

| Command | Reply after `0\r` |
|---|---|
| `ID` | `FLUKE 189, V2.02,<serial>\r` |
| `QM` | `QM,+000.271 mV DC\r`, the reading on the display. Works while LOGGING. |
| `QD 0` | `QD,` then the meter's clock as a 32-bit count of 0.1 s |
| `QD 2` | `QD,` then the logging memory, binary, with no `\r` at the end |

Never send a command that changes the meter. Memory is cleared by hand on the meter.

## Live readings

- Replies take about 50 ms, but the value changes only about 4 times a second.
- Overload is `+ Out of range. mV DC` or `- Out of range. ...`, with the unit.
- For up to 0.5 s after the dial or range changes it sends the previous number with
  the new unit, or `- OFF -`, or a false `Out of range`. `tests/dial-turn.txt` is a
  real capture of this and `Fluke189.judge()` filters it.
- Not captured yet: Hz, %, s, dBm, dBV, S, AC+DC and the mA range.

## Logging memory (`QD 2`)

Everything is little-endian. After `QD,`: an 18-byte header, then 32 bytes per record.

Header: bytes 0-1 record count, 2-5 first value, 6 decimals, 7 prefix (signed: -1 is
milli, 0 none, 1 kilo), 8-9 settings, 12 function (0x02 was mV AC, 0x04 mV DC, 0x09
ohms; the rest are unknown), others unknown.

Record, `struct` format `<IbbIIiiIBBI`: start (0.1 s), decimals, prefix, min, max,
sum, sum's high part, samples, status, unknown, end (0.1 s).

- value = raw / 10^decimals x 1000^prefix; average = sum / samples.
- A raw min or max of the form 0x70xxxxxx means overload.
- Status bit 0x80 marks the last record. Others seen: 0x05 normal, 0x04 range
  change, 0x08 cut short.
- The memory holds 995 records, and logging stops when it is full. The split of
  288 intervals and 707 events noted here before is not a limit: a 1 s log filled it in 992 s (Dec 29, 2026).
- Real time = PC time now - (QD 0 clock - start) / 10. The meter's clock is set right.

`fluke189.py` has a working decoder (`decode_log`). `tests/data/` has real logs.
The ohms one holds a record of 150.06 / 150.089 / 150.12 and one overload.

## Fluke 289, for later

Also answers `ID` and `QM`, but at 115200 baud, and `QM` returns more fields. Nothing
here has been tested on one: the IR receiver is too slow for that speed.

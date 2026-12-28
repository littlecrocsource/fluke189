"""The command-line tool, with a cable that hears its own light."""
from pathlib import Path

import pytest

import fluke189

LOG = (Path(__file__).parent / "data" / "log-ohms-2-records.bin").read_bytes()


class Port:
    """A serial port with the meter's reply to one command waiting on it."""

    def __init__(self, reply, echo):
        self.reply, self.echo, self.waiting, self.timeout = reply, echo, b"", 1

    in_waiting = property(lambda self: len(self.waiting))

    def reset_input_buffer(self):
        self.waiting = b""

    def write(self, data):
        self.waiting += (data if self.echo else b"") + self.reply

    def read(self, count):
        out, self.waiting = self.waiting[:count], self.waiting[count:]
        return out

    def read_until(self, end):
        line, found, _ = self.waiting.partition(end)
        return self.read(len(line + found))


@pytest.mark.parametrize("echo", [False, True])
def test_echo_is_not_part_of_the_reply(echo):
    assert fluke189.query(Port(LOG, echo), "QD 2", 0.05) == LOG
    assert fluke189.read_meter(Port(b"0\rQM,+0.16 Ohms\r", echo)) == (0.16, "Ω")


def test_only_an_echo_is_no_answer():
    assert fluke189.query(Port(b"", True), "ID", 0.05) == b""
    assert fluke189.read_meter(Port(b"", True)) is None


def test_a_file_saved_with_the_echo_still_opens():
    rows = fluke189.decode_log(LOG)
    assert len(rows) == 2 and fluke189.decode_log(b"QD 2\r" + LOG) == rows

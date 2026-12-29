"""Zero never has a minus sign, anywhere a number is shown."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from meterview.data import number_text  # noqa: E402
from meterview.link import Link  # noqa: E402
from meterview.live import LivePage  # noqa: E402
from meterview.meters.fluke189 import parse  # noqa: E402
from meterview.plot import TrendPlot  # noqa: E402


@pytest.mark.parametrize("value, decimals, text", [
    (-0.0, 2, "0.00"), (-0.004, 2, "0.00"), (-0.006, 2, "−0.01"), (0.0, 0, "0"), (-12.5, 1, "−12.5"), (3.14159, 3, "3.142")])
def test_number_text(value, decimals, text):
    assert number_text(value, decimals) == text


def test_live_shows_a_plain_zero(tmp_path):
    QApplication.instance() or QApplication([])
    live = LivePage(Link(), tmp_path)
    live.on_reading(time.time(), parse("-0.00 Ohms"))
    live.show_reading(time.time(), False)
    live.fill_table()
    assert live.shown(live.last.value) == ("0.00", "Ω")
    assert live.min.text() == live.max.text() == "0.00 Ω"
    live.conversion.factor, live.conversion.unit = 100, "mA"
    live.conversion.source_unit = "Ω"
    live.converted.setChecked(True)
    assert not live.shown(-0.0)[0].startswith("−")
    live.timer.stop()


def test_axis_shows_a_plain_zero():
    QApplication.instance() or QApplication([])
    assert TrendPlot().values.tickStrings([-0.1, -1e-17, 0.1], 1, 0.1) == ["−0.1", "0.0", "0.1"]

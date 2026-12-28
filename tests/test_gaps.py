"""Labels above the stretches without readings: none may touch another or the unit."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from meterview.plot import TrendPlot  # noqa: E402


@pytest.fixture
def plot():
    app = QApplication.instance() or QApplication([])
    made = TrendPlot()
    made.resize(1000, 500)
    made.show()
    made.view.setXRange(0, 100, padding=0)
    made.view.setYRange(0, 1, padding=0)
    made.set_unit("mV AC+DC", 1.0)
    app.processEvents()
    yield made
    made.close()


def draw(plot, *gaps):
    """Draw gaps given as (start, end), and return the labels' texts after checking their places."""
    plot.draw_gaps([(np.float64(a), np.float64(b), f"No reading, {b - a} s") for a, b in gaps],
                   np.float64(0), np.float64(100))         # the app's times are numpy numbers
    QApplication.processEvents()
    shown = [label for label in plot.gap_labels if label.isVisible()]
    boxes = [plot.unit.mapRectToScene(plot.unit.itemRect())]
    boxes += [label.mapRectToScene(label.boundingRect()) for label in shown]
    for before, after in zip(boxes, boxes[1:]):
        assert before.right() < after.left()
    assert boxes[-1].right() <= plot.view.sceneBoundingRect().right() + 2
    assert sum(region.isVisible() for region in plot.gaps) == len(gaps)
    return [label.toPlainText() for label in shown]


def test_far_apart_gaps_have_their_own_labels(plot):
    assert draw(plot, (30, 33), (70, 79)) == ["No reading, 3 s", "No reading, 9 s"]


def test_close_gaps_share_one_label(plot):
    assert draw(plot, (30, 33), (35, 44), (80, 82)) == ["No reading, 3 s + 9 s", "No reading, 2 s"]


def test_many_close_gaps_are_counted(plot):
    assert draw(plot, *((a, a + 2) for a in range(40, 60, 4))) == ["No reading, 5 times"]


def test_labels_keep_clear_of_the_unit_and_the_edges(plot):
    assert draw(plot, (0, 3), (97, 100)) == ["No reading, 3 s", "No reading, 3 s"]


def test_labels_go_away_with_their_gaps(plot):
    draw(plot, (30, 33), (70, 79))
    assert draw(plot) == []

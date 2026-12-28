"""Notes on the plot: a small marker, with the text only under the mouse."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPointF  # noqa: E402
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
    app.processEvents()
    yield made
    made.close()


def point(plot, when, pixels=0):
    spot = plot.view.mapViewToScene(QPointF(when, 0.5))
    plot.scene().sigMouseMoved.emit(QPointF(spot.x() + pixels, spot.y()))


def showing(plot):
    return [line.label.toPlainText() for line in plot.notes if line.label.isVisible()]


def test_text_shows_only_under_the_mouse(plot):
    plot.add_note(30, "Load connected")
    assert showing(plot) == [] and len(plot.notes[0].markers) == 1
    point(plot, 30, 5)
    assert showing(plot) == ["Load connected"]
    point(plot, 30, 40)
    assert showing(plot) == []
    point(plot, 30)
    plot.leaveEvent(QEvent(QEvent.Leave))
    assert showing(plot) == []


def test_only_the_nearest_of_two_close_notes_shows(plot):
    plot.add_note(30, "first")
    plot.add_note(30.5, "second")
    point(plot, 30.5, 1)
    assert showing(plot) == ["second"]


def test_text_stays_inside_the_plot_at_both_edges(plot):
    for when in (0.2, 99.8):
        plot.add_note(when, "A note at the very edge")
        point(plot, when)
        QApplication.processEvents()
        text = plot.notes[-1].label
        box, view = text.mapRectToScene(text.boundingRect()), plot.view.sceneBoundingRect()
        assert box.left() >= view.left() - 1 and box.right() <= view.right() + 1


def test_a_note_may_contain_braces(plot):
    plot.add_note(30, "set {5 V}")
    point(plot, 30)
    assert showing(plot) == ["set {5 V}"]

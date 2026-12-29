"""The X1, X2, Y1 and Y2 cursors on Live, moved with real mouse and key events."""
import math
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from meterview import cursors, measuring  # noqa: E402
from meterview.link import Link  # noqa: E402
from meterview.live import LivePage  # noqa: E402
from meterview.meters.base import Reading  # noqa: E402

NAMES = ("X1", "X2", "Y1", "Y2")


@pytest.fixture
def page(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QApplication, "doubleClickInterval", staticmethod(lambda: 60))
    monkeypatch.setattr(measuring, "TYPING", 60)
    made = LivePage(Link(), tmp_path)
    made.timer.stop()
    made.resize(1400, 900)
    made.start = math.floor(time.time()) - 600
    for i in range(2400):
        made.on_reading(made.start + i / 4, Reading(12.4 + 0.2 * (i % 400 < 200), "V DC", "", 3))
    made.show()
    made.activateWindow()
    assert QTest.qWaitForWindowActive(made)
    made.cursor_button.setChecked(True)
    made.draw(time.time())
    app.processEvents()
    yield made
    made.close()


def spot(page, when=None, level=None) -> QPoint:
    """A place on the plot, in the pixels the mouse uses."""
    (left, right), (low, high) = page.plot.view.viewRange()
    at = QPointF((left + right) / 2 if when is None else page.start + when, (low + high) / 2 if level is None else level)
    return page.plot.mapFromScene(page.plot.view.mapViewToScene(at))


def drag(page, a: QPoint, b: QPoint, hold=False):
    mouse = page.plot.viewport()
    QTest.mouseMove(mouse, a)
    QTest.mousePress(mouse, Qt.LeftButton, pos=a)
    for part in (0.3, 0.6, 1.0):
        QTest.mouseMove(mouse, a + (b - a) * part)
        QTest.qWait(15)
    if not hold:
        QTest.mouseRelease(mouse, Qt.LeftButton, pos=b)


def click(page, at: QPoint):
    QTest.mouseMove(page.plot.viewport(), at)
    QTest.mouseClick(page.plot.viewport(), Qt.LeftButton, pos=at)
    QTest.qWait(100)


def turn_on(page, *names):
    for name in names:
        page.cursor_buttons[name].click()
    page.draw(time.time())
    return page.cursors


def pixel(page, axis):
    return page.plot.view.viewPixelSize()[axis]


# -- on and off ------------------------------------------------------------
def test_each_cursor_has_its_own_button(page):
    c = page.cursors
    assert [c.value(n) for n in NAMES] == [None] * 4
    for name in NAMES:
        page.cursor_buttons[name].click()
        assert c.value(name) is not None and c.lines[name].isVisible() and c.tags[name].isVisible()
        assert c.selected == name and page.cursor_hint.text().endswith(f"to move {name}")
        page.cursor_buttons[name].click()
        assert c.value(name) is None and not c.lines[name].isVisible() and not c.tags[name].isVisible()
    assert page.cursor_hint.text() == "Turn on a cursor to measure"


def test_a_cursor_starts_inside_the_time_and_values_shown(page):
    c = turn_on(page, *NAMES)
    page.cursors.clear()
    page.plot.view.setXRange(page.start + 500, page.start + 900, padding=0)      # readings end at 600
    page.on_moved()
    c.at["X1"] = page.start + 10.0                         # last used out of view
    turn_on(page, *NAMES)
    assert page.start + 500 < c.value("X1") < c.value("X2") < page.start + 600
    low, high = page.plot.view.viewRange()[1]
    assert low < c.value("Y1") < c.value("Y2") < high


def test_the_cursors_button_hides_everything_and_brings_it_back(page):
    c = turn_on(page, "X1", "Y1")
    was = c.value("X1"), c.value("Y1")
    page.cursor_button.setChecked(False)
    assert not page.cursor_row.isVisible() and not page.measurements.isVisible() and c.levels == []
    assert not any(line.isVisible() for line in [*c.lines.values(), *c.tags.values()])
    click(page, spot(page, 100))                           # nothing to move
    page.cursor_button.setChecked(True)
    assert (c.value("X1"), c.value("Y1")) == was and c.lines["X1"].isVisible()


def test_clear(page):
    c = turn_on(page, *NAMES)
    next(b for b in page.cursor_row.findChildren(measuring.QPushButton) if b.text() == "Clear").click()
    assert not any(c.on.values()) and not any(b.isChecked() for b in page.cursor_buttons.values())


# -- mouse -----------------------------------------------------------------
def test_drag_lines(page):
    c = turn_on(page, "X1", "Y1")
    drag(page, spot(page, c.value("X1") - page.start), spot(page, 420))
    assert c.value("X1") == pytest.approx(page.start + 420, abs=2 * pixel(page, 0))
    assert c.value("X1") in page.series.t                  # it rests on a reading
    drag(page, spot(page, level=c.value("Y1")), spot(page, level=12.55))
    assert c.value("Y1") == pytest.approx(12.55, abs=2 * pixel(page, 1)) and c.selected == "Y1"
    assert c.value("Y1") == pytest.approx(round(c.value("Y1"), 3), abs=1e-12)
    assert page.follow                                     # the plot itself was not dragged


def test_drag_by_the_name(page):
    c = turn_on(page, "X1", "X2")
    tag = c.tags["X1"]
    a = page.plot.mapFromScene(tag.mapToScene(tag.boundingRect().center()))
    drag(page, a, a + QPoint(100, 0))
    assert c.value("X1") == pytest.approx(page.start + 200 + 100 * pixel(page, 0), abs=2 * pixel(page, 0))
    assert c.selected == "X1"


def test_the_axis_holds_still_while_a_level_is_dragged(page):
    c = turn_on(page, "Y1")
    before = page.plot.view.viewRange()[1]
    drag(page, spot(page, level=c.value("Y1")), spot(page, level=before[1]) - QPoint(0, 40), hold=True)
    page.draw(time.time())
    assert page.plot.view.viewRange()[1] == before and c.value("Y1") <= before[1] + 0.001
    QTest.mouseRelease(page.plot.viewport(), Qt.LeftButton, pos=spot(page, level=before[1]))
    page.draw(time.time())
    assert page.plot.view.viewRange()[1][1] > before[1]    # then it makes room


def test_a_cursor_turned_off_in_the_middle_of_a_drag_stays_off(page):
    c = turn_on(page, "Y1")
    a = spot(page, level=c.value("Y1"))
    drag(page, a, a - QPoint(0, 30), hold=True)
    page.on_reading(time.time(), Reading(100.0, "Ω", "", 1))
    QTest.mouseMove(page.plot.viewport(), a)
    QTest.mouseRelease(page.plot.viewport(), Qt.LeftButton, pos=a)
    assert c.value("Y1") is None


def test_click_moves_the_selected_cursor(page):
    c = turn_on(page, "X1", "Y1")
    was = c.value("X1")
    click(page, spot(page, 330, 12.45))
    assert c.value("Y1") == pytest.approx(12.45, abs=2 * pixel(page, 1)) and c.value("X1") == was
    click(page, spot(page, was - page.start, 12.6))        # on X1's line: selects it, moves nothing
    assert c.selected == "X1" and c.value("X1") == was
    click(page, spot(page, 330, 12.5))
    assert c.value("X1") == pytest.approx(page.start + 330, abs=2 * pixel(page, 0))


def test_a_double_click_follows_again_and_moves_no_cursor(page):
    c = turn_on(page, "X1", "Y1")
    was = c.value("X1"), c.value("Y1")
    for selected in ("X1", "Y1"):
        c.select(selected)
        page.follow = False
        at, mouse = spot(page, 330, 12.55), page.plot.viewport()
        QTest.mouseMove(mouse, at)
        QTest.mouseClick(mouse, Qt.LeftButton, pos=at)
        QTest.mouseDClick(mouse, Qt.LeftButton, pos=at)
        QTest.qWait(120)
        assert page.follow and (c.value("X1"), c.value("Y1")) == was


def test_dragging_the_plot_still_moves_it(page):
    c = turn_on(page, "X1")
    was, left = c.value("X1"), page.plot.view.viewRange()[0][0]
    drag(page, spot(page, 400, 12.55), spot(page, 300, 12.55))
    assert not page.follow and page.plot.view.viewRange()[0][0] > left + 50
    assert c.value("X1") == was and c.lines["X1"].value() == was


def test_clicking_a_note_moves_nothing(page):
    c = turn_on(page, "X1")
    was = c.value("X1")
    page.add_note(page.start + 330, "Load connected")
    click(page, spot(page, 330, 12.5) + QPoint(3, 0))
    assert c.value("X1") == was and page.plot.notes[0].label.isVisible()


# -- keys ------------------------------------------------------------------
@pytest.mark.parametrize("from_button", [False, True])
def test_arrow_keys(page, from_button):
    c = turn_on(page, "X1", "Y1")
    for name, more, less, axis in (("X1", Qt.Key_Right, Qt.Key_Left, 0), ("Y1", Qt.Key_Up, Qt.Key_Down, 1)):
        c.select(name)
        target, was = page.cursor_buttons[name] if from_button else page.plot, c.value(name)
        QTest.keyClick(target, more)
        one = c.value(name) - was
        assert 0 < one <= max(2 * pixel(page, axis), 0.25)
        QTest.keyClick(target, more, Qt.ShiftModifier)
        assert c.value(name) - was > 5 * one
        QTest.keyClick(target, less, Qt.ShiftModifier)
        QTest.keyClick(target, less)
        assert c.value(name) == pytest.approx(was, abs=2 * pixel(page, axis))


def test_a_nudge_always_reaches_the_next_reading_or_digit(page):
    c = turn_on(page, "X1", "Y1")
    page.plot.view.setXRange(c.value("X1") - 1, c.value("X1") + 1, padding=0)
    page.plot.view.setYRange(c.value("Y1") - 0.002, c.value("Y1") + 0.002, padding=0)
    for name, step in (("X1", 0.25), ("Y1", 0.001)):
        c.select(name)
        was = c.value(name)
        for count in (1, 2, 3):
            c.nudge(1)
            assert c.value(name) == pytest.approx(was + count * step, abs=1e-6)
        c.nudge(-1)
        assert c.value(name) == pytest.approx(was + 2 * step, abs=1e-6)


# -- typed levels ----------------------------------------------------------
def type_in(page, name, text):
    box = page.level_boxes[name]
    box.selectAll()
    box.setFocus()
    for letter in text:                                    # QTest itself cannot type a real minus sign
        QApplication.sendEvent(box, QKeyEvent(QEvent.KeyPress, 0, Qt.NoModifier, letter))
    if not text:
        QTest.keyClick(box, Qt.Key_Delete)
    QTest.qWait(120)
    return box


def test_typed_levels(page):
    c = page.cursors
    box = type_in(page, "Y1", "12,5")
    assert c.value("Y1") == 12.5 and page.cursor_buttons["Y1"].isChecked()
    page.draw(time.time())
    assert box.hasFocus() and box.text() == "12,5"         # not rewritten under the person's hands
    page.level_boxes["Y2"].setFocus()
    page.draw(time.time())
    assert box.text() == "12.500"
    type_in(page, "Y1", "")
    assert c.value("Y1") is None and not page.cursor_buttons["Y1"].isChecked()


@pytest.mark.parametrize("wrong", ["12.5x", "-", "nan", "inf", "1e99"])
def test_a_wrong_entry_is_marked_and_changes_nothing(page, wrong):
    c = page.cursors
    type_in(page, "Y1", "12.5")
    box = type_in(page, "Y1", wrong)
    assert box.property("bad") and c.value("Y1") == 12.5
    page.draw(time.time())
    assert box.text() == wrong                             # still there to be corrected
    c.put("Y1", 12.45)                                     # or replaced by moving the line
    assert box.text() == "12.450" and not box.property("bad")


def test_a_negative_level_as_the_box_shows_it(page):
    page.cursors.put("Y1", -0.25)
    assert page.level_boxes["Y1"].text() == "−0.250"
    type_in(page, "Y1", "−0.3")
    assert page.cursors.value("Y1") == -0.3


# -- as the plot changes ---------------------------------------------------
def test_x_stays_on_its_moment_and_y_stays_in_view(page):
    c = turn_on(page, "X1", "Y1")
    was = c.value("X1")
    c.put("Y1", 15.0)
    page.draw(time.time())
    assert page.plot.view.viewRange()[1][1] > 15 and c.lines["Y1"].isVisible()
    for i in range(40):
        page.on_reading(page.start + 600 + 10 * i, Reading(12.4, "V DC", "", 3))
    page.draw(page.start + 1000)
    assert c.value("X1") == was and not c.lines["X1"].isVisible() and not c.tags["X1"].isVisible()
    page.set_span(None)
    assert c.lines["X1"].isVisible() and c.lines["X1"].value() == was


def test_moving_a_level_while_paused_does_not_scroll_the_plot(page):
    turn_on(page, "Y1")
    page.pause_button.setChecked(True)
    before = page.plot.view.viewRange()[0]
    time.sleep(0.3)
    page.cursors.put("Y1", 14.0)
    assert page.plot.view.viewRange()[0] == before and page.plot.view.viewRange()[1][1] > 14


def test_levels_follow_converted(page):
    c = page.cursors
    c.put("Y1", 12.5)
    page.converted.setChecked(True)
    page.factor.setText("100")
    page.to_unit.setText("mA")
    page.draw(time.time())
    assert page.converting and c.value("Y1") == 12.5
    box = page.level_boxes["Y1"]
    assert float(box.text()) == 1250 and page.panel.names["Y1"].text() == "Y1, mA"
    type_in(page, "Y1", "1260")
    assert c.value("Y1") == pytest.approx(12.6)
    page.as_measured.setChecked(True)
    box.clearFocus()
    page.draw(time.time())
    assert page.panel.names["Y1"].text() == "Y1, volts"
    page.converted.setChecked(False)


def test_a_change_of_function_turns_the_levels_off(page):
    c = turn_on(page, *NAMES)
    page.on_reading(time.time(), Reading(100.0, "Ω", "", 1))
    assert c.levels == [] and c.at["Y1"] is None and c.value("X1") is not None
    page.draw(time.time())
    turn_on(page, "Y1")
    assert 90 < c.value("Y1") < 110


def test_a_log_axis(page):
    c = turn_on(page, "Y1")
    c.put("Y1", 12.5)
    page.set_axis("log")
    page.draw(time.time())
    assert c.lines["Y1"].value() == pytest.approx(math.log10(12.5)) and c.lines["Y1"].isVisible()
    c.nudge(1)
    assert 12.5 < c.value("Y1") < 12.52
    c.put("Y1", -1.0)                                      # a log axis has no place for it
    page.draw(time.time())
    assert c.value("Y1") == -1 and not c.lines["Y1"].isVisible()


def test_close_cursors_keep_both_names_readable(page):
    c = turn_on(page, *NAMES)
    c.put("X2", c.value("X1") + 1)
    c.put("Y2", c.value("Y1") + 0.001)
    for a, b in (("X1", "X2"), ("Y1", "Y2")):
        first, second = (c.tags[n].mapRectToScene(c.tags[n].boundingRect()) for n in (a, b))
        assert not first.intersects(second)


def test_a_cursor_never_covers_the_label_of_a_gap(page):
    c = turn_on(page, "X1", "X2")
    page.series.gaps.append((page.start + 380, page.start + 400))
    def label():
        page.draw(time.time())
        QApplication.processEvents()
        shown = [text for text in page.plot.gap_labels if text.isVisible()]
        assert [text.toPlainText() for text in shown] == ["No reading, 20 s"]
        return shown[0].mapRectToScene(shown[0].boundingRect())
    c.put("X2", page.start + 550)
    c.put("X1", page.start + 100)
    above = label()
    c.put("X1", page.start + 390)                          # and at once, not only when the plot is next drawn
    for box in (page.plot.gap_labels[0].mapRectToScene(page.plot.gap_labels[0].boundingRect()), label()):
        assert box.top() >= above.bottom() - 1
        assert not any(box.intersects(tag.mapRectToScene(tag.boundingRect())) for tag in c.tags.values() if tag.isVisible())
    c.put("X1", page.start + 100)
    assert label() == above


def test_no_cursors_before_the_first_reading(tmp_path):
    QApplication.instance() or QApplication([])
    page = LivePage(Link(), tmp_path)
    page.timer.stop()
    page.cursor_button.setChecked(True)
    assert not any(b.isEnabled() for b in [*page.cursor_buttons.values(), *page.level_boxes.values()])

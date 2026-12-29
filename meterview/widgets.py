"""Small pieces every screen uses."""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QBoxLayout, QButtonGroup, QComboBox, QHBoxLayout, QLabel, QPushButton, QWidget


def span_text(seconds: float) -> str:
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min {seconds % 60:02d} s"
    return f"{seconds // 3600} h {seconds % 3600 // 60:02d} min"


def clock(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%H:%M:%S")


def label(text="", role="", name="") -> QLabel:
    made = QLabel(text)
    if role:
        made.setProperty("role", role)
    if name:
        made.setObjectName(name)
    return made


def restyle(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def choices(parent, options, picked, action):
    """A row of buttons where one is pressed."""
    row, group = QHBoxLayout(), QButtonGroup(parent)
    row.setSpacing(4)
    for name, value in options:
        button = QPushButton(name, checkable=True, checked=value == picked)
        button.clicked.connect(lambda _=False, v=value: action(v))
        group.addButton(button)
        row.addWidget(button)
    return row


def combo(options, picked, action, name) -> QComboBox:
    """A list to choose from. `name` is for screen readers."""
    box = QComboBox()
    box.setAccessibleName(name)
    for text, value in options:
        box.addItem(text, value)
    box.setCurrentIndex([v for _, v in options].index(picked))
    box.currentIndexChanged.connect(lambda _: action(box.currentData()))
    return box


class Toolbar(QWidget):
    """One row of tools, or two when the window is narrow."""

    def __init__(self):
        super().__init__()
        self.row = QBoxLayout(QBoxLayout.LeftToRight, self)
        self.row.setContentsMargins(0, 0, 0, 0)

    def minimumSizeHint(self):
        return QSize(560, 42)

    def resizeEvent(self, event):
        self.arrange()

    def arrange(self):
        needs = sum(self.row.itemAt(i).sizeHint().width() for i in range(self.row.count())) + 16
        way = QBoxLayout.LeftToRight if self.width() >= needs else QBoxLayout.TopToBottom
        if way != self.row.direction():
            self.row.setDirection(way)
            self.setMinimumHeight(self.row.sizeHint().height())
            self.updateGeometry()

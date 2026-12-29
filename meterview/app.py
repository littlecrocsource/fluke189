"""The window: header, screens and starting up."""
from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QHBoxLayout, QMainWindow, QMessageBox,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from . import theme
from .compare import ComparePage
from .link import Link, ports
from .live import LivePage, label
from .saved import SavedPage

HOME = Path(__file__).resolve().parent.parent


class Window(QMainWindow):
    def __init__(self, port: str | None = None, folder: Path = HOME / "recordings"):
        super().__init__()
        self.setWindowTitle("Meter trends")
        self.resize(1440, 900)
        self.link = Link(self)
        self.live = LivePage(self.link, folder)
        self.saved = SavedPage(self.link, folder)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.live)
        self.pages.addWidget(self.saved)
        self.compare = ComparePage(self.link, self.live, folder)
        self.pages.addWidget(self.compare)
        body = QWidget(objectName="page")
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self._header())
        col.addWidget(self.pages, 1)
        self.setCentralWidget(body)
        self.link.connected.connect(self.on_connected)
        self.timer = QTimer(self, interval=500, timeout=self.refresh)
        self.timer.start()
        self.fixed_port = port
        self.list_ports()
        if self.port.count():
            self.toggle_link()
        self.refresh()

    def _header(self):
        head = QWidget(objectName="head")
        head.setAttribute(Qt.WA_StyledBackground)
        row = QHBoxLayout(head)
        row.setContentsMargins(24, 11, 24, 11)
        row.setSpacing(6)
        self.title = label("Meter", name="title")
        row.addWidget(self.title)
        row.addSpacing(18)
        self.nav = QButtonGroup(self)
        for name, page in (("Live", self.live), ("Saved log", self.saved), ("Compare", self.compare)):
            button = QPushButton(name, checkable=True, checked=page is self.live)
            button.setProperty("role", "nav")
            button.clicked.connect(lambda _=False, p=page: self.pages.setCurrentWidget(p))
            self.nav.addButton(button)
            row.addWidget(button)
        row.addStretch()
        self.status = label("", "soft")
        self.lost = label("Meter not answering", name="lost")
        self.port = QComboBox()
        self.port.setAccessibleName("Serial port")
        self.port.setMinimumWidth(170)
        self.button = QPushButton("Connect", clicked=self.toggle_link)
        for item in (self.status, self.lost, self.port, self.button):
            row.addWidget(item)
            row.addSpacing(8)
        return head

    def list_ports(self):
        found = [self.fixed_port] if self.fixed_port else ports()
        if found != [self.port.itemText(i) for i in range(self.port.count())]:
            keep = self.port.currentText()
            self.port.clear()
            self.port.addItems(found)
            if keep in found:
                self.port.setCurrentText(keep)

    def toggle_link(self):
        if self.link.running:
            self.live.stop_recording("Disconnected")
            self.link.stop()
            self.live.gap_event = None
            self.live.last_time = 0.0
        elif self.port.currentText():
            self.link.start(self.port.currentText())
        self.refresh()

    def on_connected(self, ident: str):
        name = self.link.meter.name
        self.title.setText(name)
        self.title.setToolTip(ident)
        self.live.name = name.lower().replace(" ", "")
        self.setWindowTitle(name)

    def refresh(self):
        on = self.link.running
        busy = self.link.downloading
        waiting = on and not busy and (self.live.lost or not self.live.last_time)
        if not on:
            self.list_ports()
        self.port.setVisible(not on and self.port.count() > 0)
        self.lost.setVisible(waiting)
        self.status.setVisible(not waiting)
        self.button.setText("Disconnect" if on else "Connect")
        self.button.setEnabled(on or self.port.count() > 0)
        self.status.setText(f"<span style='color:{theme.DOT}'>●</span>&nbsp; " + ("Downloading the log" if busy else f"Connected on {self.port.currentText()}") if on
                            else "Not connected" if self.port.count() else "No USB serial cable found")
        self.saved.refresh()
        self.compare.refresh()

    def closeEvent(self, event):
        if self.live.recorder and self.isVisible():
            answer = QMessageBox.question(self, "Still recording", "Stop recording and close? The file is saved either way.",
                                          QMessageBox.Close | QMessageBox.Cancel, QMessageBox.Cancel)
            if answer != QMessageBox.Close:
                event.ignore()
                return
        self.live.stop_recording("Window closed")
        self.saved.finish()
        self.link.stop()
        event.accept()


def main():
    options = argparse.ArgumentParser(prog="meterview", description="Record and plot readings from a Fluke meter.")
    options.add_argument("--port", help="serial port, such as /dev/ttyUSB0 (default: find it)")
    options.add_argument("--folder", type=Path, default=HOME / "recordings", help="where recordings are saved")
    chosen = options.parse_args()
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(theme.QSS)
    window = Window(chosen.port, chosen.folder.expanduser())
    window.show()
    signal.signal(signal.SIGINT, lambda *_: app.quit())        # Ctrl+C in the terminal
    app.aboutToQuit.connect(lambda: (window.live.stop_recording("Closed"), window.link.stop()))
    sys.exit(app.exec())

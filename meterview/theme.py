"""Colors and widget styling, taken from the approved mockup."""
from pathlib import Path

BG, PANEL, FIELD, PLOT = "#14171b", "#2c323a", "#1d2127", "#1a1e23"
LINE, EDGE, GRID = "#2c323a", "#46505b", "#2f363f"
TEXT, SOFT, WHITE = "#e8ecf0", "#a9b4bf", "#ffffff"
AMBER, RED, HOT, BLUE, LOW, CURSOR, DOT = "#ffc53d", "#ff9d85", "#ff7a59", "#4aa8ff", "#7cc7ff", "#a5d9ff", "#6cc4ff"
HEAT = [(0.0, "#2f7fd6"), (0.3, "#4fb8d8"), (0.62, "#ffc53d"), (0.9, "#ff5a3c")]
ARROW = (Path(__file__).parent / "arrow.svg").as_posix()
SANS = "'IBM Plex Sans','Noto Sans','Ubuntu','DejaVu Sans',sans-serif"
MONO = "'IBM Plex Mono','Noto Sans Mono','Ubuntu Mono','DejaVu Sans Mono',monospace"

QSS = f"""
* {{ font-family: {SANS}; font-size: 15px; color: {TEXT}; }}
QMainWindow, QDialog, QMessageBox {{ background: {BG}; }}
QWidget#page, QWidget#side, QWidget#head {{ background: {BG}; }}
QWidget#head {{ border-bottom: 1px solid {LINE}; }}
QWidget#side {{ border-right: 1px solid {LINE}; }}
QLabel#title {{ font-size: 18px; font-weight: 600; }}
QLabel[role="soft"] {{ color: {SOFT}; }}
QLabel[role="small"] {{ color: {SOFT}; font-size: 14px; }}
QLabel[role="bold"] {{ font-weight: 600; }}
QLabel[role="trouble"] {{ color: {RED}; font-size: 14px; }}
QLabel[role="mono"] {{ font-family: {MONO}; }}
QLabel#now {{ font-family: {MONO}; font-size: 48px; font-weight: 600; color: {AMBER}; }}
QLabel#now[lost="true"] {{ color: #7d8894; }}
QLabel#unit {{ font-family: {MONO}; font-size: 20px; }}
QLabel#max {{ font-family: {MONO}; color: {RED}; }}
QLabel#min {{ font-family: {MONO}; color: {LOW}; }}
QLabel#cursors {{ font-family: {MONO}; color: {CURSOR}; }}
QLabel#lost {{ background: {HOT}; color: {BG}; font-weight: 600; border-radius: 6px; padding: 9px 14px; }}
QPushButton, QComboBox, QLineEdit {{ min-height: 40px; border: 1px solid {EDGE}; border-radius: 6px; background: transparent; padding: 0 12px; }}
QComboBox, QLineEdit {{ background: {FIELD}; }}
QLineEdit {{ font-family: {MONO}; selection-background-color: {EDGE}; }}
QLineEdit[bad="true"] {{ border-color: {HOT}; }}
QPushButton:hover, QComboBox:hover {{ border-color: {SOFT}; }}
QPushButton:focus, QComboBox:focus, QLineEdit:focus {{ border: 2px solid {CURSOR}; }}
QPushButton:checked {{ background: {PANEL}; border-color: {WHITE}; }}
QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled {{ color: #6b7682; border-color: {LINE}; }}
QComboBox#measuring:disabled {{ color: {TEXT}; }}
QPushButton#go {{ min-height: 46px; border: 0; background: {AMBER}; color: {BG}; font-weight: 600; }}
QPushButton#go:hover {{ background: #ffd36b; }}
QPushButton#go:disabled {{ background: {PANEL}; color: #7d8894; }}
QPushButton#go:focus {{ border: 2px solid {WHITE}; }}
QPushButton[role="nav"] {{ border: 0; padding: 0 18px; font-weight: 500; }}
QPushButton[role="nav"]:checked {{ background: {PANEL}; color: {WHITE}; }}
QPushButton[role="tab"] {{ border: 0; border-radius: 0; border-bottom: 2px solid transparent; padding: 0 2px; font-weight: 600; background: transparent; }}
QPushButton[role="tab"]:checked {{ border-bottom: 2px solid {AMBER}; }}
QComboBox::drop-down {{ border: 0; width: 28px; }}
QComboBox::down-arrow {{ image: url({ARROW}); width: 12px; height: 8px; }}
QComboBox QAbstractItemView {{ background: {FIELD}; border: 1px solid {EDGE}; selection-background-color: {PANEL}; outline: 0; }}
QTableWidget {{ background: {BG}; border: 0; gridline-color: transparent; }}
QTableWidget::item {{ border-bottom: 1px solid {LINE}; padding: 0 4px; }}
QToolTip {{ background: {FIELD}; color: {TEXT}; border: 1px solid {EDGE}; padding: 6px; }}
QScrollBar:vertical {{ background: {BG}; width: 12px; }}
QScrollBar::handle:vertical {{ background: {EDGE}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""

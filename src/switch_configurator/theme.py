"""Colors, type and the application style sheet.

The accent is the light blue of a Cisco console cable. Green means only "link is up". VLANs take patch-cable colors.
"""
from pathlib import Path
from PySide6.QtGui import QFont, QFontDatabase

ROOM, RAIL, RAISED, LINE = "#1c2023", "#15181a", "#2b3136", "#3a4247"
PLATE, SOCKET, FIELD = "#434b51", "#0d0f10", "#121517"
TEXT, MUTED = "#eef1f2", "#a9b3b8"
CABLE, CABLE_INK = "#8fd0f2", "#0b2533"
LINK, ERROR, TRUNK, PLAIN = "#58d873", "#ff7a59", "#e8ecee", "#b9c2c6"
CABLES = ("#f0c63c", "#b59cf0", "#f08fb8", "#5cc9b5", "#d9a066", "#7f9ff0", "#c3d957")

CHEVRON = (Path(__file__).parent / "assets/chevron.png").as_posix()


def cable_colors(vlans):
    """One cable color per VLAN. VLAN 1 stays gray. Colors repeat after seven, so numbers are always shown too."""
    return {number: CABLES[i % len(CABLES)] for i, number in enumerate(sorted(n for n in vlans if n != 1))} | {1: PLAIN}


def face(size, bold=False):
    """Bahnschrift is the DIN lettering used on equipment labels. It ships with Windows 10 and later."""
    font = QFont("Bahnschrift" if "Bahnschrift" in QFontDatabase.families() else "Segoe UI", size)
    font.setBold(bold)
    return font


def text_font(size, bold=False):
    font = QFont("Segoe UI", size); font.setBold(bold)
    return font


STYLE = f"""
QWidget {{ background:{ROOM}; color:{TEXT}; font-family:'Segoe UI'; font-size:13px; }}
QLabel, QCheckBox {{ background:transparent; }}
QLabel#brand {{ font-family:'Bahnschrift','Segoe UI'; font-size:25px; font-weight:600; }}
QLabel#heading {{ font-family:'Bahnschrift','Segoe UI'; font-size:17px; font-weight:600; }}
QLabel#muted, QLabel#eyebrow {{ color:{MUTED}; }}
QLabel#error {{ color:{ERROR}; }}
QLabel#warning {{ background:#3a2a24; border-left:4px solid {ERROR}; padding:10px 12px; }}
QPushButton {{ background:#343b40; border:1px solid #343b40; padding:8px 14px; border-radius:5px; }}
QPushButton:hover {{ background:#414a50; border-color:#414a50; }}
QPushButton:focus {{ border:1px solid {CABLE}; }}
QPushButton#quiet {{ background:transparent; border-color:transparent; color:{MUTED}; padding:6px 2px; font-size:12px; }}
QPushButton#quiet:hover {{ color:{TEXT}; background:{RAISED}; }}
QPushButton#quiet:focus {{ border:1px solid {CABLE}; }}
QTableWidget {{ background:{FIELD}; border:1px solid {LINE}; gridline-color:#262c30; }}
QPushButton:checked {{ background:#4b565d; border-color:#4b565d; }}
QPushButton#primary {{ background:{CABLE}; color:{CABLE_INK}; border-color:{CABLE}; font-weight:600; }}
QPushButton#primary:enabled:hover {{ background:#b4e1f8; }}
QPushButton#primary:focus {{ border:1px solid #ffffff; }}
QPushButton:disabled, QPushButton#primary:disabled {{ color:#737e84; background:#24292d; border:1px solid #2e3539; }}
QLineEdit, QComboBox, QPlainTextEdit, QTextBrowser {{ background:{FIELD}; border:1px solid {LINE}; border-radius:4px; padding:7px; selection-background-color:#2f6e8e; }}
QPlainTextEdit {{ font-family:'Consolas'; font-size:12px; }}
QTextBrowser#details {{ background:transparent; border:none; padding:0; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border:1px solid {CABLE}; }}
QLineEdit:disabled, QComboBox:disabled {{ color:#737e84; }}
QComboBox::drop-down {{ border:none; width:24px; }}
QComboBox::down-arrow {{ image:url("{CHEVRON}"); width:12px; height:12px; }}
QPlainTextEdit#plain {{ font-family:'Segoe UI'; font-size:13px; background:transparent; border:none; padding:0; }}
QComboBox QAbstractItemView {{ background:{RAISED}; border:1px solid #59656c; selection-background-color:#2f6e8e; }}
QToolTip {{ background:{RAISED}; color:{TEXT}; border:1px solid #59656c; padding:6px; }}
QTreeWidget {{ background:{FIELD}; alternate-background-color:#181c1e; border:1px solid {LINE}; border-radius:4px; }}
QTreeWidget::item {{ padding:9px 6px; border-bottom:1px solid #262c30; }}
QTreeWidget::item:selected {{ background:#2c556b; color:#ffffff; }}
QHeaderView::section {{ background:{RAISED}; color:{MUTED}; border:none; padding:9px 8px; }}
QSplitter::handle {{ background:{ROOM}; width:12px; }}
QListWidget {{ background:transparent; border:none; }}
QTabWidget::pane {{ border:none; border-top:1px solid {LINE}; }}
QTabWidget#pages::pane {{ border:none; }}
QTabBar::tab {{ background:transparent; color:{MUTED}; padding:9px 4px; margin-right:18px; border-bottom:3px solid transparent; }}
QTabBar::tab:hover {{ color:{TEXT}; }}
QTabBar::tab:selected {{ color:{TEXT}; border-bottom:3px solid {CABLE}; }}
QGroupBox {{ border:1px solid {LINE}; border-radius:6px; margin-top:16px; padding-top:20px; font-weight:600; }}
QGroupBox::title {{ subcontrol-origin:margin; left:12px; color:{MUTED}; }}
QCheckBox {{ spacing:8px; }}
QCheckBox::indicator, QListWidget::indicator {{ width:14px; height:14px; border:1px solid {MUTED}; border-radius:3px; background:{FIELD}; }}
QCheckBox::indicator:checked, QListWidget::indicator:checked {{ background:{CABLE}; border-color:{CABLE}; }}
QRadioButton::indicator {{ width:14px; height:14px; border:1px solid {MUTED}; border-radius:8px; background:{FIELD}; }}
QRadioButton::indicator:checked {{ background:{CABLE}; border-color:{CABLE}; }}
QCheckBox::indicator:disabled {{ border-color:{LINE}; }}
QProgressBar {{ background:{RAISED}; border:none; border-radius:2px; }}
QProgressBar::chunk {{ background:{CABLE}; }}
QScrollBar:vertical {{ background:transparent; width:12px; }}
QScrollBar::handle:vertical {{ background:#4a545a; min-height:25px; border-radius:4px; margin:2px; }}
QScrollBar:horizontal {{ background:transparent; height:12px; }}
QScrollBar::handle:horizontal {{ background:#4a545a; min-width:25px; border-radius:4px; margin:2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
"""


def fit(dialog, width, height):
    """Open a dialog at this size, or smaller so its buttons stay above the taskbar on a small screen."""
    room = dialog.screen().availableGeometry()
    dialog.resize(min(width, room.width() - 20), min(height, room.height() - 50))

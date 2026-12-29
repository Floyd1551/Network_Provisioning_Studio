"""The parts of the window around the device: side menu, start page, history and port details."""
from datetime import datetime, timezone
from html import escape
from pathlib import Path
import re
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSplitter,
    QStyle, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from .port_errors import explain
from .undo import possible
from .theme import CABLE, LINE, MUTED, PLATE, RAIL, RAISED, SOCKET, TEXT, face


class RailButton(QAbstractButton):
    def __init__(self, title, glyph):
        super().__init__()
        self.glyph = glyph
        self.setText(title); self.setCheckable(True); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus); self.setFixedHeight(62)

    def sizeHint(self): return QSize(88, 62)

    def paintEvent(self, _):
        painter = QPainter(self); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = self.isChecked() or self.underMouse()
        box = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        painter.setPen(QPen(QColor(CABLE), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(RAISED) if self.isChecked() else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QPen(QColor(CABLE if self.isChecked() else TEXT if lit else MUTED), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.save(); painter.translate(self.width() / 2 - 11, 9); getattr(self, "draw_" + self.glyph)(painter); painter.restore()
        painter.setPen(QColor(TEXT if lit else MUTED)); painter.setFont(face(9))
        painter.drawText(QRectF(0, 36, self.width(), 18), Qt.AlignmentFlag.AlignCenter, self.text())

    # Each icon is drawn on a 22 by 22 square.
    def draw_device(self, p):
        p.drawRoundedRect(QRectF(0, 5, 22, 12), 2, 2)
        for x in (4, 9, 14): p.drawRect(QRectF(x, 9, 3, 4))

    def draw_console(self, p):
        p.drawRoundedRect(QRectF(0, 2, 22, 18), 2, 2); p.drawPolyline([QPointF(5, 7), QPointF(9, 11), QPointF(5, 15)]); p.drawLine(12, 15, 17, 15)

    def draw_output(self, p):
        p.drawRoundedRect(QRectF(3, 1, 16, 20), 2, 2)
        for y in (7, 11, 15): p.drawLine(7, y, 15, y)

    def draw_history(self, p):
        p.drawEllipse(QRectF(1, 1, 20, 20)); p.drawPolyline([QPointF(11, 6), QPointF(11, 11), QPointF(15, 13)])

    def draw_router(self, p):
        p.drawEllipse(QRectF(1, 1, 20, 20)); p.drawLine(6, 8, 16, 8); p.drawLine(6, 14, 16, 14)
        p.drawPolyline([QPointF(13, 5), QPointF(16, 8), QPointF(13, 11)]); p.drawPolyline([QPointF(9, 11), QPointF(6, 14), QPointF(9, 17)])

    def draw_firewall(self, p):
        p.drawRect(QRectF(1, 3, 20, 16)); p.drawLine(1, 8, 21, 8); p.drawLine(1, 14, 21, 14)
        for x, y in ((8, 3), (15, 3), (11, 8), (8, 14), (15, 14)): p.drawLine(x, y, x, y + 5)

    def draw_plan(self, p):
        p.drawRect(QRectF(7, 1, 8, 6)); p.drawRect(QRectF(0, 15, 8, 6)); p.drawRect(QRectF(14, 15, 8, 6))
        p.drawPolyline([QPointF(4, 15), QPointF(4, 11), QPointF(18, 11), QPointF(18, 15)]); p.drawLine(11, 7, 11, 11)

    def draw_saved(self, p): p.drawPolygon([QPointF(5, 1), QPointF(17, 1), QPointF(17, 21), QPointF(11, 16), QPointF(5, 21)])


class Rail(QWidget):
    """The side menu. It drives a tab widget whose own tabs are hidden."""
    def __init__(self, tabs, version):
        super().__init__()
        self.setObjectName("rail"); self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(f"#rail {{ background:{RAIL}; }}"); self.setFixedWidth(104)
        self.tabs, self.group = tabs, QButtonGroup(self)
        self.column = QVBoxLayout(self); self.column.setContentsMargins(8, 14, 8, 12); self.column.setSpacing(2)
        self.column.addStretch()
        self.report = QPushButton("Report a\nproblem"); self.report.setObjectName("quiet"); self.report.setToolTip("Save what the app knows about a fault, without passwords"); self.column.addWidget(self.report)
        note = QLabel(version); note.setObjectName("muted"); note.setAlignment(Qt.AlignmentFlag.AlignCenter); self.column.addWidget(note)
        tabs.currentChanged.connect(self.follow)

    def add(self, page, title, glyph, tip):
        index = self.tabs.addTab(page, title)
        item = RailButton(title, glyph); item.setToolTip(tip)
        self.group.addButton(item, index); self.column.insertWidget(index, item)
        item.clicked.connect(lambda: self.tabs.setCurrentIndex(index))
        self.follow(self.tabs.currentIndex())

    def follow(self, index):
        if self.group.button(index): self.group.button(index).setChecked(True)


class CablePicture(QWidget):
    """A console cable and a console port. The plug moves in while the app is connecting."""
    def __init__(self):
        super().__init__()
        self.gap, self.motion = 1.0, QVariantAnimation(self)
        self.setFixedSize(420, 96); self.setAccessibleName("A console cable next to a console port")
        self.motion.setDuration(350); self.motion.valueChanged.connect(self.move_plug)

    def move_plug(self, value): self.gap = value; self.update()

    def plug(self, inserted):
        end = 0.0 if inserted else 1.0
        if self.motion.endValue() == end or (self.motion.endValue() is None and self.gap == end): return
        self.motion.stop(); self.motion.setStartValue(self.gap); self.motion.setEndValue(end)
        if self.isVisible() and self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration): self.motion.start()
        else: self.move_plug(end)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shift = -46 * self.gap
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(PLATE)); p.drawRoundedRect(QRectF(318, 12, 92, 72), 5, 5)
        p.setBrush(QColor(SOCKET)); p.drawRoundedRect(QRectF(334, 28, 46, 40), 3, 3); p.drawRect(QRectF(380, 41, 6, 14))
        cable = QPainterPath(QPointF(0, 58)); cable.cubicTo(90, 58, 100, 22, 170, 22); cable.cubicTo(230, 22, 230, 48, 296 + shift, 48)
        p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(QColor(CABLE), 11)); p.drawPath(cable)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(CABLE)); p.drawRoundedRect(QRectF(286 + shift, 37, 24, 22), 3, 3)
        p.setBrush(QColor("#dfe6e9")); p.drawRoundedRect(QRectF(308 + shift, 33, 44, 30), 3, 3)
        p.setPen(QPen(QColor("#c9a24a"), 1.5))
        for y in range(38, 60, 4): p.drawLine(QPointF(340 + shift, y), QPointF(350 + shift, y))


class StartPage(QWidget):
    def __init__(self):
        super().__init__()
        column = QVBoxLayout(self); column.setSpacing(10); column.addStretch(2)
        self.picture = CablePicture(); column.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignHCenter); column.addSpacing(14)
        self.title = QLabel(); self.title.setObjectName("brand"); self.title.setTextFormat(Qt.TextFormat.PlainText); self.title.setAlignment(Qt.AlignmentFlag.AlignCenter); column.addWidget(self.title)
        self.text = QLabel(); self.text.setObjectName("muted"); self.text.setTextFormat(Qt.TextFormat.PlainText); self.text.setWordWrap(True); self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setFixedWidth(460); self.text.setMinimumHeight(40); column.addWidget(self.text, 0, Qt.AlignmentFlag.AlignHCenter)
        row = QHBoxLayout(); row.addStretch()
        self.choose = QPushButton("Choose a port myself"); self.saved = QPushButton("Open a saved device"); self.manager = QPushButton("Open Device Manager"); self.manager.setObjectName("primary"); self.manager.hide()
        row.addWidget(self.manager); row.addWidget(self.choose); row.addWidget(self.saved); row.addStretch()
        column.addSpacing(8); column.addLayout(row); column.addStretch(3)

    def say(self, title, text, inserted=False, driver=False):
        self.manager.setVisible(driver)
        self.title.setText(title); self.text.setText(text); self.picture.plug(inserted)
        self.text.setFixedHeight(max(40, self.text.heightForWidth(self.text.width())))


class EmptyTree(QTreeWidget):
    """A list that says what belongs in it while it is empty."""
    def __init__(self, columns, message):
        super().__init__()
        self.message = message
        self.setHeaderLabels(columns); self.setRootIsDecorated(False)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.topLevelItemCount(): return
        painter = QPainter(self.viewport()); painter.setPen(QColor(MUTED))
        painter.drawText(self.viewport().rect().adjusted(30, 20, -30, -20), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)


class HistoryPage(QWidget):
    undo_wanted = Signal(str)

    def __init__(self):
        super().__init__()
        column = QVBoxLayout(self)
        title = QLabel("History"); title.setObjectName("brand"); column.addWidget(title)
        note = QLabel("Every change the app has sent, with a backup taken first. Backups can contain passwords, so protect the folder."); note.setObjectName("muted"); note.setWordWrap(True); column.addWidget(note)
        split = QSplitter(); column.addWidget(split, 1)
        self.list = EmptyTree(["When", "Device", "Result"], "No changes yet. Each change you apply is listed here with its backup.")
        self.list.setColumnWidth(0, 170); self.list.setColumnWidth(1, 200)
        self.commands = QPlainTextEdit(); self.commands.setReadOnly(True); self.commands.setPlaceholderText("Select a change to see the commands that were sent.")
        split.addWidget(self.list); split.addWidget(self.commands); split.setSizes([640, 520])
        row = QHBoxLayout(); self.why = QLabel(); self.why.setObjectName("muted"); self.why.setWordWrap(True); row.addWidget(self.why, 1)
        self.undo = QPushButton("Undo this change…"); self.undo.setEnabled(False); self.undo.clicked.connect(lambda: self.undo_wanted.emit(self.folder())); row.addWidget(self.undo)
        self.open = QPushButton("Open backup folder"); row.addWidget(self.open); column.addLayout(row)
        self.root = ""
        self.list.currentItemChanged.connect(self.show_commands)
        self.open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder())))

    def folder(self):
        item = self.list.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else self.root

    def show_rows(self, rows, root):
        kept, self.root = self.folder(), str(root)
        self.list.clear()
        for stamp, device, status, path in rows:
            try: when = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone().strftime("%d %b %Y, %H:%M")
            except ValueError: when = stamp
            item = QTreeWidgetItem([when, device, status[:1].upper() + status[1:]]); item.setData(0, Qt.ItemDataRole.UserRole, path)
            self.list.addTopLevelItem(item)
            if path == kept: self.list.setCurrentItem(item)
        if not self.list.currentItem(): self.commands.clear()

    def show_commands(self, item, _=None):
        reason = possible(item.data(0, Qt.ItemDataRole.UserRole)) if item else ""
        self.undo.setEnabled(bool(item) and not reason); self.why.setText(reason)
        if not item: self.commands.clear(); return
        try: self.commands.setPlainText((Path(item.data(0, Qt.ItemDataRole.UserRole)) / "commands.txt").read_text(encoding="utf-8"))
        except OSError: self.commands.setPlainText("The commands for this change are not stored as text. Open the backup folder to see its files.")


STATES = {"connected": "Up", "notconnect": "No link", "disabled": "Turned off", "err-disabled": "Stopped by an error"}
LABELS = {"description": "Description", "enabled": "Port", "mode": "Mode", "access_vlan": "VLAN", "voice_vlan": "Voice VLAN", "native_vlan": "Native VLAN",
          "allowed_vlans": "Allowed VLANs", "poe": "Power (PoE)", "speed": "Speed", "duplex": "Duplex", "portfast": "PortFast", "bpduguard": "BPDU Guard"}


def plain(key, value, vlans):
    """One setting in words."""
    if key == "enabled": return "Turned on" if value else "Turned off"
    if key == "voice_vlan" and not value: return "None"
    if key in ("access_vlan", "voice_vlan", "native_vlan"): return f"{value} {vlans.get(value, '')}".strip()
    return str(value).capitalize() if key != "description" else value or "None"


def rows_html(rows):
    """Everything here can come from a device, so it is escaped."""
    cell = f"padding:5px 8px 5px 0; border-bottom:1px solid {LINE};"
    return "<table width='100%' cellspacing='0'>" + "".join(f"<tr><td width='38%' style='{cell} color:{MUTED}'>{escape(str(a))}</td><td style='{cell}'>{escape(str(b))}</td></tr>" for a, b in rows) + "</table>"


def port_html(port, vlans, count, pending, connected, bundle=None, bundling=()):
    speed = re.sub(r"^a-(\d+)$", r"\1 Mbps, negotiated", port.speed)
    now = [("Link", STATES.get(port.status, port.status)), ("Current speed", speed), ("Current power", port.poe.capitalize() + (f", {port.watts} W" if port.watts != "—" else ""))]
    if bundle: now.append(("Bundle", f"{bundle.name}, with {', '.join(n for n in bundle.ports if n != port.name) or 'no other port'}"))
    trunk = port.config["mode"] == "trunk"
    skip = {"access_vlan", "voice_vlan"} if trunk else {"native_vlan", "allowed_vlans"} if port.config["mode"] == "access" else set()
    if port.metadata.get("stopped"): now.insert(1, ("Why", explain(port.metadata["stopped"])))
    config = [(LABELS.get(key, key), plain(key, value, vlans)) for key, value in port.config.items() if key not in skip and value is not None]
    head = lambda text: f"<p style='font-family:Bahnschrift; font-size:17px; margin:0 0 6px 0'>{escape(text)}</p>"
    waiting = "<br>" + head("Waiting to be applied") + rows_html((LABELS.get(k, k), plain(k, v, vlans)) for k, v in pending.items()) if pending else ""
    if bundling: waiting += ("" if pending else "<br>" + head("Waiting to be applied")) + "".join(f"<p style='margin:0'>{escape(line)}</p>" for line in bundling)
    more = f"<p style='color:{MUTED}; margin:0 0 6px 0'>{count} ports selected. Showing the first.</p>" if count > 1 else ""
    return (f"<table width='100%' cellspacing='0'><tr><td width='50%' style='padding-right:28px'>{head(port.name)}{more}{rows_html(now + config)}</td>"
            f"<td width='50%'>{head('Connected here')}{connected}{waiting}</td></tr></table>")

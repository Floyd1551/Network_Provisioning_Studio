"""Cards, inspector and actions for devices that are not switches. The library decides what they contain."""
from PySide6.QtCore import Qt, Signal
from .panel import CARD, CardDelegate, FACE
from .theme import LINK, MUTED
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget)
from .model import natural_key

KEY = Qt.ItemDataRole.UserRole


def words(name): return name.replace("_", " ").capitalize().replace("Ssh", "SSH")


class EquipmentView(QWidget):
    requested = Signal(str, list)  # action id, selected keys
    wanted = Signal(str, list)  # table title, selected keys whose settings should be read

    def __init__(self, parent=None):
        super().__init__(parent)
        self.device = None
        layout = QVBoxLayout(self)
        row = QHBoxLayout(); layout.addLayout(row)
        self.section = QComboBox(); self.section.setMinimumWidth(190); self.section.currentIndexChanged.connect(self.render_items)
        self.search = QLineEdit(); self.search.setPlaceholderText("Filter by any value"); self.search.textChanged.connect(self.render_items)
        row.addWidget(self.section); row.addWidget(self.search, 1)
        self.heading = QLabel(); self.heading.setObjectName("eyebrow"); layout.addWidget(self.heading)
        splitter = QSplitter(); layout.addWidget(splitter, 1)
        self.items = QListWidget(); self.items.setItemDelegate(CardDelegate(self.items))
        self.items.setViewMode(QListWidget.ViewMode.IconMode); self.items.setMovement(QListWidget.Movement.Static); self.items.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.items.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection); self.items.setSpacing(6); self.items.setWordWrap(True); self.items.setUniformItemSizes(True)
        self.items.itemSelectionChanged.connect(self.selected)
        splitter.addWidget(self.items)
        side = QWidget(); self.side = QVBoxLayout(side)
        title = QLabel("Details"); title.setObjectName("heading"); self.side.addWidget(title)
        self.details = QPlainTextEdit(); self.details.setReadOnly(True); self.details.setObjectName("plain"); self.side.addWidget(self.details)
        self.buttons = {}
        self.read = QPushButton("Read settings"); self.read.setVisible(False); self.side.addWidget(self.read)
        self.read.clicked.connect(lambda: self.wanted.emit(self.table().title, self.keys()))
        splitter.addWidget(side); splitter.setSizes([1010, 300])
        self.note = QLabel(); self.note.setObjectName("muted"); self.note.setWordWrap(True); layout.addWidget(self.note)

    def table(self): return self.section.currentData()

    def keys(self): return [item.data(KEY) for item in self.items.selectedItems()]

    def show_device(self, device):
        current = self.table().title if self.table() and self.device and self.device.driver_id == device.driver_id else None
        kept, self.device = self.keys() if current else [], device
        self.section.blockSignals(True); self.section.clear()
        for table in device.layout: self.section.addItem(f"{table.title} ({len(device.tables[table.title])})", table)
        self.section.setCurrentIndex(next((i for i, table in enumerate(device.layout) if table.title == current), 0))
        self.section.blockSignals(False)
        self.heading.setText(device.platform)
        self.note.setText(device.persistence)
        for widget in self.buttons.values(): self.side.removeWidget(widget); widget.deleteLater()
        self.buttons = {}
        for action in device.actions:
            widget = self.buttons[action.id] = QPushButton(action.label)
            widget.clicked.connect(lambda _=False, ident=action.id: self.requested.emit(ident, self.keys()))
            self.side.addWidget(widget)
        self.render_items(kept)

    def clear(self): self.device = None; self.items.clear(); self.section.clear(); self.details.clear()

    def render_items(self, kept=()):
        kept = kept if isinstance(kept, list) else self.keys()
        self.items.clear()
        table = self.table()
        if not self.device or not table: return
        needle = self.search.text().strip().lower()
        for row in sorted(self.device.tables[table.title], key=lambda row: natural_key(row[table.key])):
            if needle and not any(needle in value.lower() for value in row.values()): continue
            item = QListWidgetItem("\n".join(filter(None, (row[table.key], row.get(table.detail, "")[:40], ("● " + row[table.state]) if table.state else ""))))
            item.setData(KEY, row[table.key]); item.setSizeHint(CARD)
            good = table.state and row[table.state] == table.good
            item.setData(FACE, dict(title=row[table.key], lines=([row[table.state]] if table.state else []) + [row.get(table.detail, "")], led=(LINK if good else MUTED) if table.state else None))
            item.setToolTip("\n".join(f"{words(k)}: {v}" for k, v in row.items() if v))
            self.items.addItem(item); item.setSelected(row[table.key] in kept)
        self.selected()

    def selected(self):
        if not self.device or not self.table(): return
        table, keys = self.table(), self.keys()
        rows = [row for row in self.device.tables[table.title] if row[table.key] in keys]
        if rows: lines = [f"{len(rows)} selected", ""] + [f"{words(k)}: {v}" for k, v in rows[0].items() if v and k != "rest"]
        else: lines = ["Select an item to see its details.", ""] + [f"{k}: {v}" for k, v in self.device.facts.items()]
        self.details.setPlainText("\n".join(lines))
        for action in self.device.actions:
            self.buttons[action.id].setVisible(action.table in ("", table.title))
            unread = bool(table.more) and action.prove in table.fields and not all(row[action.prove] for row in rows)
            self.buttons[action.id].setEnabled(not action.table or (not unread and (len(keys) == 1 if action.prompt else bool(keys))))
            self.buttons[action.id].setToolTip("Read this item's settings first." if action.table and rows and unread else "")
        self.read.setVisible(bool(table.more)); self.read.setEnabled(bool(keys))


class ActionReview(QDialog):
    def __init__(self, plan, simulated, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Review change"); self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        title = QLabel(plan.action.label.rstrip("…")); title.setObjectName("brand"); layout.addWidget(title)
        table = next((t for t in plan.device.layout if t.title == plan.action.table), None)
        names = ["the whole device"] if table is None else [row[table.key] + (f" ({row[table.detail]})" if table.detail and row[table.detail] != row[table.key] else "") for row in plan.rows]
        for text, style in ((f"{plan.device.hostname} • {plan.device.platform} • {'SIMULATED' if simulated else 'LIVE'}", ""), ("Applies to: " + ", ".join(names), ""), (plan.action.warning, "color:#ff7a59")):
            if text: line = QLabel(text); line.setTextFormat(Qt.TextFormat.PlainText); line.setWordWrap(True); line.setStyleSheet(style); layout.addWidget(line)
        layout.addWidget(QLabel("These commands will be sent:"))
        commands = QPlainTextEdit("\n".join(plan.commands)); commands.setReadOnly(True); layout.addWidget(commands)
        proof = "The device is read again afterwards to check that it worked." if plan.action.prove else "The result cannot be proven from the device's status, so check the equipment itself."
        note = QLabel(proof + " " + plan.device.persistence); note.setWordWrap(True); layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        self.send = buttons.addButton("Send commands", QDialogButtonBox.ButtonRole.AcceptRole)
        self.send.setAutoDefault(False)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)

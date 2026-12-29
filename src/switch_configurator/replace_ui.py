"""Choose the old switch, check which port goes where, and stage its settings on the connected one."""
from html import escape
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout
from .binder import table
from .binder_ui import write
from .dialogs import words
from .model import natural_key
from .panel_layout import short
from .replace import build, cable_list, configured, in_use, match, staying
from .theme import fit
from .wording import plural, when


class ReplaceDialog(QDialog):
    def __init__(self, device, records, parent=None):
        super().__init__(parent)
        self.device, self.records, self.changes, self.record = device, records, None, None
        self.setWindowTitle("Replace a switch"); fit(self, 900, 700)
        column = QVBoxLayout(self); column.addWidget(words("Set this switch up like another one", "brand"))
        column.addWidget(words(f"The ports, VLANs and bundles of the old switch are staged on {device.hostname}, the switch you are connected to. The old one can be of another brand, and does not have to work any more: what the app last read from it is enough. Nothing is sent until you review and apply.", "muted"))
        row = QHBoxLayout(); column.addLayout(row); row.addWidget(QLabel("Old switch"))
        self.source = QComboBox(); row.addWidget(self.source, 1)
        for r in records: self.source.addItem(f"{r['name']}  {r['model']}  (read {when(r['date'])}" + (f", serial number {r['serials'][0]})" if r["serials"] else ")"))
        self.table = QTableWidget(0, 3); self.table.setHorizontalHeaderLabels(["Old port", "Used for", "New port"]); self.table.verticalHeader().hide(); self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(38); self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setColumnWidth(0, 150); self.table.setColumnWidth(2, 220); self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch); column.addWidget(self.table, 2)
        self.summary = words("", "heading"); column.addWidget(self.summary)
        self.notes = QPlainTextEdit(); self.notes.setReadOnly(True); column.addWidget(self.notes, 1)
        row = QHBoxLayout(); column.addLayout(row)
        self.save_button = QPushButton("Save cable list…"); self.save_button.clicked.connect(self.save_list); row.addWidget(self.save_button); row.addStretch()
        cancel = QPushButton("Cancel"); cancel.clicked.connect(self.reject); row.addWidget(cancel)
        self.stage_button = QPushButton("Stage these settings"); self.stage_button.setObjectName("primary"); self.stage_button.clicked.connect(self.accept); row.addWidget(self.stage_button)
        self.source.currentIndexChanged.connect(self.choose); self.choose(0)

    def choose(self, index):
        self.record = self.records[index]; mapping = match(self.record, self.device)
        names = sorted({*in_use(self.record), *configured(self.record)}, key=natural_key); ports = {p["name"]: p for p in self.record["ports"]}
        self.table.setRowCount(0); self.table.setRowCount(len(names)); self.boxes = {}
        for i, name in enumerate(names):
            p = ports[name]; use = ", ".join(n for n, _ in p["neighbors"]) or p["config"]["description"]
            for j, text in enumerate((short(name), (use + ("" if p["status"] == "connected" else "  (no link)")).strip())): self.table.setItem(i, j, QTableWidgetItem(text))
            box = QComboBox(); box.addItem("Leave out", None)
            for target, port in self.device.ports.items():
                if port.manageable: box.addItem(short(target), target)
            box.setCurrentIndex(max(0, box.findData(mapping.get(name)))); box.currentIndexChanged.connect(self.work_out); self.boxes[name] = box; self.table.setCellWidget(i, 2, box)
        self.work_out()

    def mapping(self): return {name: box.currentData() for name, box in self.boxes.items() if box.currentData()}

    def work_out(self, _=None):
        try: self.changes, notes = build(self.record, self.device, self.mapping())
        except ValueError as error: self.changes = None; self.summary.setText(str(error)); self.notes.setPlainText(""); self.stage_button.setEnabled(False); return
        parts = [plural(n, word) for n, word in ((len(self.changes.ports), "port"), (len(self.changes.vlans), "VLAN"), (len(self.changes.bundles), "bundle")) if n]
        self.summary.setText("To be staged: " + ", ".join(parts) if parts else "There is nothing to change: the new switch already has these settings.")
        extra = [staying(self.record), "Its name, address and login are not moved by this step. Use First-time setup for those, after the old switch is unplugged. Two devices with one address disturb each other."]
        self.notes.setPlainText("\n".join("• " + n for n in [*notes, *filter(None, extra)])); self.stage_button.setEnabled(bool(self.changes))

    def list_html(self):
        rows = cable_list(self.record, self.device, self.mapping()); title = f"Moving cables from {self.record['name']} to {self.device.model}"
        return f"<html><head><meta charset='utf-8'><title>{escape(title)}</title></head><body style='font-family:Segoe UI,Arial'><h1>{escape(title)}</h1>" + table(("Old port", "New port", "Leads to", "Moved"), [(*r, "") for r in rows], (20, 20, 45, 15)) + "</body></html>"

    def save_list(self):
        name, _ = QFileDialog.getSaveFileName(self, "Save cable list", str(Path.home() / "Documents" / f"{self.record['name']} cables.pdf"), "PDF (*.pdf);;Web page (*.html)")
        if not name: return
        try: write(self.list_html(), name)
        except OSError as error: QMessageBox.warning(self, "Not saved", str(error))

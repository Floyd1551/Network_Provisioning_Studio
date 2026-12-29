"""What the health check found, with a fix to stage where there is a safe one."""
import copy
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget
from .chrome import LABELS
from .dialogs import words
from .hardening import SETTINGS
from .health import LEVELS
from .panel_layout import short
from .theme import fit
from .vendors import get_driver
from .wording import plain, plural

ROLE = Qt.ItemDataRole.UserRole


class HealthDialog(QDialog):
    def __init__(self, device, report, changes, parent=None):
        super().__init__(parent)
        self.device, self.report, self.changes, self.staged = device, report, copy.deepcopy(changes), {}
        self.setWindowTitle("Health check"); fit(self, 1000, 640)
        column = QVBoxLayout(self); column.addWidget(words("Health check of " + device.hostname, "brand"))
        counts = [f"{sum(f.level == level for f in report.findings)} to {name}" for level, name in (("act", "fix soon"), ("improve", "improve"), ("tidy", "tidy up")) if any(f.level == level for f in report.findings)]
        column.addWidget(words(("Found: " + ", ".join(counts) + ". " if counts else "Nothing stands out. ") + "Nothing is sent from here. A fix is staged, and you review the commands before they are applied.", "muted"))
        split = QSplitter(); column.addWidget(split, 1)
        self.list = QTreeWidget(); self.list.setHeaderHidden(True); self.list.setWordWrap(True); split.addWidget(self.list)
        for level, title in LEVELS.items():
            found = [f for f in report.findings if f.level == level]
            if not found: continue
            head = QTreeWidgetItem([title]); head.setFlags(Qt.ItemFlag.ItemIsEnabled); self.list.addTopLevelItem(head)
            for f in found: item = QTreeWidgetItem([f.title]); item.setToolTip(0, f.title); item.setData(0, ROLE, report.findings.index(f)); head.addChild(item)
            head.setExpanded(True)
        about = QTreeWidgetItem(["What was checked"]); about.setData(0, ROLE, -1); self.list.addTopLevelItem(about)
        side = QWidget(); box = QVBoxLayout(side); box.setContentsMargins(14, 4, 4, 4); split.addWidget(side); split.setSizes([400, 580]); split.setStretchFactor(1, 1)
        self.title, self.why, self.how = words("", "heading"), words(""), words("", "muted"); [box.addWidget(w) for w in (self.title, self.why, self.how)]
        self.effect = words(""); box.addWidget(self.effect)
        self.ports = QListWidget(); self.ports.itemChanged.connect(self.count); box.addWidget(self.ports, 1); self.gap = QLabel(); box.addWidget(self.gap, 1)
        row = QHBoxLayout(); box.addLayout(row); self.stage = QPushButton("Stage this fix"); self.stage.setObjectName("primary"); self.stage.clicked.connect(self.add); row.addWidget(self.stage); row.addStretch()
        self.error = words("", "warning"); self.error.hide(); box.addWidget(self.error)
        line = QHBoxLayout(); column.addLayout(line); self.waiting = words("", "muted"); line.addWidget(self.waiting, 1)
        self.done_button = QPushButton("Close"); self.done_button.clicked.connect(self.accept); line.addWidget(self.done_button)
        self.list.currentItemChanged.connect(lambda item, _: self.show_item(item))
        first = self.list.topLevelItem(0); self.list.setCurrentItem(first.child(0) if first.childCount() else first)

    def current(self):
        item = self.list.currentItem(); index = item.data(0, ROLE) if item else None
        return self.report.findings[index] if index is not None and index >= 0 else None

    def show_item(self, item):
        f = self.current(); self.error.hide()
        if f is None:
            self.title.setText("What was checked"); self.why.setText("\n".join("• " + t for t in self.report.checked)); self.how.setText("Not checked:\n" + "\n".join("• " + t for t in self.report.skipped)); self.effect.setText("")
        else: self.title.setText(f.title); self.why.setText(f.why); self.how.setText(f.how); self.effect.setText(self.effect_of(f))
        self.ports.blockSignals(True); self.ports.clear()
        for name in f.ports if f else ():
            note = self.device.ports[name].config["description"]; row = QListWidgetItem(short(name) + (f"  {note}" if note else "")); row.setData(ROLE, name)
            if name in f.fix and f.key not in self.staged: row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable); row.setCheckState(Qt.CheckState.Checked if f.chosen else Qt.CheckState.Unchecked)
            self.ports.addItem(row)
        self.ports.blockSignals(False); self.ports.setVisible(bool(f and f.ports)); self.gap.setVisible(not (f and f.ports)); self.how.setVisible(bool(self.how.text())); self.effect.setVisible(bool(self.effect.text())); self.count()

    def effect_of(self, f):
        parts = []
        if f.fix:
            kinds = {tuple(patch.items()) for patch in f.fix.values()}
            parts = [f"{LABELS.get(k, k)} {plain(k, v, {}).lower()}" for k, v in next(iter(kinds))] if len(kinds) == 1 else ["a description on each port, such as " + repr(next(iter(f.fix.values()))["description"])] if f.key == "names" else ["loop protection where it is missing"]
        parts += [f"a new VLAN {n}" for n in f.vlans] + [f"{SETTINGS[k].title.lower() if k != 'smart_install' else SETTINGS[k].title} {SETTINGS[k].done}" for k in f.system]
        return "The fix: " + ", ".join(parts) + "." if parts else ""

    def ticked(self): return [r.data(ROLE) for i in range(self.ports.count()) if (r := self.ports.item(i)).flags() & Qt.ItemFlag.ItemIsUserCheckable and r.checkState() == Qt.CheckState.Checked]

    def count(self, _=None):
        f = self.current(); self.stage.setVisible(bool(f and f.fixable)); self.waiting.setText(plural(len(self.staged), "fix").replace("fixs", "fixes") + " staged. Choose Review and apply on the Device page to go on." if self.staged else "")
        if not f or not f.fixable: return
        number = len(self.ticked()); done = f.key in self.staged and self.staged[f.key] is f
        self.stage.setText("Staged" if done else f"Stage this fix for {plural(number, 'port')}" if f.fix else "Stage this fix"); self.stage.setEnabled(not done and (number > 0 or not f.fix))

    def add(self):
        """Put the fix with the other staged changes, or say why that is not possible."""
        f, candidate = self.current(), copy.deepcopy(self.changes)
        try:
            for name in self.ticked():
                patch = candidate.ports.setdefault(name, {})
                for key, value in f.fix[name].items():
                    if patch.get(key, value) != value: raise ValueError(f"{name} already has a different {LABELS.get(key, key)} waiting. Apply or discard that first.")
                    patch[key] = value
            candidate.vlans |= {n: name for n, name in f.vlans.items() if n not in candidate.vlans}; candidate.system |= f.system
            get_driver(self.device.driver_id).commands(candidate, self.device)
        except ValueError as error: self.error.setText(str(error)); self.error.show(); return
        self.changes = candidate; self.staged[f.key] = f; self.show_item(self.list.currentItem())

"""Find a port or device, and test ports, cables and SFP modules."""
from html import escape
import threading
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QMessageBox, QProgressBar, QPushButton, QSplitter,
    QTabWidget, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)
from . import port_tests as tests
from .activity import Task
from .dialogs import words
from .panel_layout import short
from .risks import risks
from .model import ChangeSet
from .theme import ERROR, LINK, MUTED, fit

COLORS = {"good": LINK, "watch": "#f0c53a", "bad": ERROR, "unknown": MUTED}


def verdict(result, title=""):
    return (f"<h3>{escape(title)}</h3>" if title else "") + f"<p><span style='color:{COLORS[result.level]}'>■</span>&nbsp;<b>{tests.LEVELS[result.level]}</b></p>" + "".join(f"<p>{escape(line)}</p>" for line in result.lines)


class PortTestDialog(QDialog):
    said, linked = Signal(str), Signal(str, bool)

    def __init__(self, service, device, chosen="", parent=None):
        super().__init__(parent)
        self.service, self.device, self.task, self.closing, self.stop = service, device, None, False, threading.Event()
        self.setWindowTitle("Find and test"); fit(self, 900, 640)
        column = QVBoxLayout(self); column.addWidget(words("Find and test on " + device.hostname, "brand"))
        self.tabs = QTabWidget(); column.addWidget(self.tabs, 1)
        ios = device.driver_id == "cisco_ios"

        page = QWidget(); box = QVBoxLayout(page); self.tabs.addTab(page, "Find")
        box.addWidget(words("Which port does this cable go to?", "heading"))
        box.addWidget(words("Choose Start watching, then unplug the cable at the wall or at the device. The port that loses its link appears here. Plug the cable in again to be sure. Watching only reads from the switch.", "muted"))
        row = QHBoxLayout(); box.addLayout(row); self.watch_button = QPushButton("Start watching"); self.watch_button.setObjectName("primary"); self.watch_button.clicked.connect(self.toggle_watch); row.addWidget(self.watch_button); row.addStretch()
        self.seen = QListWidget(); box.addWidget(self.seen, 1); self.linked.connect(self.link_changed)
        box.addWidget(words("Where is this device plugged in?", "heading"))
        row = QHBoxLayout(); box.addLayout(row)
        self.wanted = QLineEdit(); self.wanted.setPlaceholderText("Name, IP address or MAC address"); self.wanted.returnPressed.connect(self.find); row.addWidget(self.wanted, 1)
        self.find_button = QPushButton("Find device"); self.find_button.clicked.connect(self.find); row.addWidget(self.find_button)
        self.answer = words(""); self.answer.setMinimumHeight(44); box.addWidget(self.answer)

        page = QWidget(); box = QVBoxLayout(page); self.tabs.addTab(page, "Port and cable")
        row = QHBoxLayout(); box.addLayout(row)
        self.port = QComboBox(); row.addWidget(self.port, 1)
        for name, p in device.ports.items(): self.port.addItem(short(name) + (f"  {p.config['description']}" if p.config["description"] else ""), name)
        self.port.setCurrentIndex(max(0, self.port.findData(chosen)))
        self.test_button = QPushButton("Test port"); self.test_button.setObjectName("primary"); self.test_button.clicked.connect(self.test_port); row.addWidget(self.test_button)
        self.cable_button = QPushButton("Test cable…"); self.cable_button.clicked.connect(self.test_cable); row.addWidget(self.cable_button)
        self.about = words("", "muted"); box.addWidget(self.about)
        self.report = QTextBrowser(); self.report.setObjectName("details"); box.addWidget(self.report, 1)
        self.port.currentIndexChanged.connect(lambda _: (self.report.clear(), self.allow()))

        page = QWidget(); box = QVBoxLayout(page); self.tabs.addTab(page, "SFP modules")
        box.addWidget(words("Reads the light, temperature and power of every module and compares them with the module's own limits. The light level is remembered, so a slow loss shows up the next time you check.", "muted"))
        row = QHBoxLayout(); box.addLayout(row); self.sfp_button = QPushButton("Check all modules"); self.sfp_button.setObjectName("primary"); self.sfp_button.clicked.connect(self.check_modules); row.addWidget(self.sfp_button); row.addStretch()
        split = QSplitter(Qt.Orientation.Vertical); box.addWidget(split, 1)
        self.table = QTableWidget(0, 7); self.table.setHorizontalHeaderLabels(["Port", "Module", "Health", "Light received", "Light sent", "Temperature", "Link"]); self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows); self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents); self.table.horizontalHeader().setStretchLastSection(True)
        self.table.currentCellChanged.connect(lambda row, *_: self.show_module(row)); split.addWidget(self.table)
        self.module = QTextBrowser(); self.module.setObjectName("details"); split.addWidget(self.module); split.setSizes([260, 220]); self.found = []

        self.other = "" if ios else "Port, cable and SFP tests are available for Cisco IOS and IOS-XE switches only, so far. Finding works here."
        self.status = words(self.other, "muted"); column.addWidget(self.status)
        self.progress = QProgressBar(); self.progress.setRange(0, 0); self.progress.setTextVisible(False); self.progress.setFixedHeight(6); self.progress.hide(); column.addWidget(self.progress)
        row = QHBoxLayout(); column.addLayout(row); row.addStretch(); self.close_button = QPushButton("Close"); self.close_button.clicked.connect(self.reject); row.addWidget(self.close_button)
        if chosen: self.tabs.setCurrentIndex(1)
        self.allow()

    def allow(self):
        free, name = self.task is None, self.port.currentData(); ios = not self.other
        watching = self.task is not None and self.watch_button.text() == "Stop watching"
        self.watch_button.setEnabled(free or watching and not self.stop.is_set())
        for widget in (self.find_button, self.port): widget.setEnabled(free)
        reason = tests.no_cable_test(self.device, name) if name else ""
        for widget in (self.test_button, self.sfp_button): widget.setEnabled(free and ios)
        self.cable_button.setEnabled(free and ios and not reason)
        self.about.setText("Test port counts damaged frames for 10 seconds and only reads. " + (reason if reason else "Test cable measures the wires and can interrupt the link for a few seconds."))

    def begin(self, text, operation, done):
        if self.task or self.closing: return
        old, self.service.log = self.service.log, self.said.emit
        self.status.setText(text); self.progress.show()
        task = self.task = Task(operation)
        def finished(result, error):
            task.wait(); self.service.log = old; self.task = None; self.progress.hide(); self.status.setText(self.other)
            if self.closing: super(PortTestDialog, self).reject(); return
            if error is None: done(result)
            else: self.status.setText(str(error))
            self.allow()
        task.done.connect(finished, Qt.ConnectionType.QueuedConnection); task.start(); self.allow()

    def toggle_watch(self):
        if self.task: self.stop.set(); self.status.setText("Stopping…"); self.allow(); return
        self.stop.clear(); self.seen.clear(); self.watch_button.setText("Stop watching")
        self.begin("Getting ready…", lambda: self.run_watch(), lambda _: None)

    def run_watch(self):
        try: tests.watch(self.service, self.device, self.linked.emit, self.stop.is_set, 0.05 if self.service.transport.simulated else 1)
        finally: self.linked.emit("done", False)

    def link_changed(self, name, up):
        if name == "done": self.watch_button.setText("Start watching"); return
        if not name: self.status.setText("Watching. Unplug the cable now."); return
        note = self.device.ports[name].config["description"] if name in self.device.ports else ""
        self.seen.insertItem(0, f"{short(name)}{f' ({note})' if note else ''} {'has a link again' if up else 'lost its link'}")

    def find(self):
        text = self.wanted.text()
        def show(result): self.answer.setText(result)
        def look():
            try: return tests.find_device(self.service, self.device, text)
            except ValueError as error: return str(error)
        self.begin("Looking…", look, show)

    def test_port(self):
        name = self.port.currentData()
        self.begin(f"Testing {short(name)}…", lambda: tests.test_port(self.service, self.device, name), lambda result: self.report.setHtml(verdict(result, f"{short(name)}")))

    def test_cable(self):
        name = self.port.currentData(); port = self.device.ports[name]
        warning = "\n\n" + "\n".join(risks(self.device, ChangeSet({name: {"enabled": True}}))) if port.status == "connected" else ""
        if QMessageBox.question(self, "Test cable", f"Test the cable on {name}?\n\nThis sends:\n" + "\n".join(tests.cable_commands(name)) + f"\n\nThe link can stop for a few seconds. No settings are changed.{warning.rstrip()}") != QMessageBox.StandardButton.Yes: return
        def show(result):
            pairs, judged = result
            rows = "".join(f"<tr><td>Pair {p.pair}&nbsp;&nbsp;</td><td>{escape(p.status)}&nbsp;&nbsp;</td><td>{f'{p.meters} m' if p.meters is not None and p.status.lower() != 'normal' else ''}</td></tr>" for p in pairs)
            self.report.setHtml(verdict(judged, f"Cable on {short(name)}") + f"<table>{rows}</table><p style='color:{MUTED}'>Lengths are estimates. They are least exact on links of 10 or 100 Mbps, on phones, and on flexible patch cables.</p>")
        self.begin(f"Testing the cable on {short(name)}…", lambda: tests.test_cable(self.service, self.device, name), show)

    def check_modules(self): self.begin("Reading the modules…", lambda: tests.read_modules(self.service, self.device), self.show_modules)

    def show_modules(self, found):
        self.found = found; self.table.setRowCount(len(found))
        if not found: self.module.setHtml("<p>The switch reports no SFP modules.</p>")
        for i, (m, state, result) in enumerate(found):
            light = lambda kind, unit: f"{m.lowest(kind):g} {unit}" if m.lowest(kind) is not None else ""
            for j, text in enumerate((short(m.port), m.part or m.type, "■ " + tests.LEVELS[result.level], light("rx", "dBm"), light("tx", "dBm"), light("temperature", "°C"), {"connected": "Up", "notconnect": "No link", "disabled": "Turned off"}.get(state, state))):
                item = QTableWidgetItem(text); self.table.setItem(i, j, item)
                if j == 2: item.setForeground(QColor(COLORS[result.level]))
        if found: worst = max(range(len(found)), key=lambda i: tests.ORDER.index(found[i][2].level)); self.table.selectRow(worst); self.show_module(worst)

    def show_module(self, row):
        if not 0 <= row < len(self.found): return
        m, _, result = self.found[row]
        def line(r):
            title, unit = tests.KINDS[r.kind]; limits = f"{r.limits[2]:g} to {r.limits[1]:g} {unit}" if len(r.limits) == 4 and None not in r.limits and r.limits[0] > r.limits[3] else "not given"
            return f"<tr><td>{title}{f' (lane {r.lane})' if r.lane else ''}&nbsp;&nbsp;&nbsp;</td><td>{'not reported' if r.value is None else f'{r.value:g} {unit}'}&nbsp;&nbsp;&nbsp;</td><td style='color:{MUTED}'>normal: {limits}</td></tr>"
        about = ", ".join(escape(x) for x in (m.type, m.part, f"serial number {m.serial}" if m.serial else "") if x)
        self.module.setHtml(verdict(result, short(m.port)) + f"<table>{''.join(map(line, m.readings))}</table><p style='color:{MUTED}'>{about}</p>")

    def reject(self):
        if self.task is None: super().reject(); return
        self.closing = True; self.stop.set(); self.close_button.setEnabled(False); self.status.setText("Finishing the last reading…")

    def closeEvent(self, event):
        if self.task is None: event.accept(); return
        event.ignore(); self.reject()

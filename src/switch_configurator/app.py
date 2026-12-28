import os
import re
import sys
import time
from itertools import groupby
from types import SimpleNamespace
from pathlib import Path
from PySide6.QtCore import Qt, QThread, QTimer, Signal, QSize, QRectF
from PySide6.QtGui import QColor, QFont, QPen, QPainter, QIcon
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QLineEdit, QPlainTextEdit, QTabWidget, QSplitter, QStackedWidget,
    QListWidget, QListWidgetItem, QAbstractItemView, QDialog, QDialogButtonBox,
    QFormLayout, QCheckBox, QMessageBox, QInputDialog, QScrollArea, QGroupBox,
    QStyledItemDelegate, QStyle)
from .model import ChangeSet, PROFILES, natural_key
from .transport import DemoTransport, SerialTransport
from .service import Service
from .provisioning.console import RouterSession
from .storage import Store
from .vendors.library import Equipment, read_only
from .vendors import DRIVERS, EQUIPMENT, get_driver, load_libraries
from . import __version__
from .activity import Activity, PortScan, Task
from .autoconnect import AutoConnect
from .connected import attach
from .login_ui import LoginBroker
from .logins import LoginBook
from .panel import JACK, NAME, PortPanel
from .panel_layout import layout as panel_layout, short

STYLE = """
QWidget { background:#101722; color:#dde6ef; font-family:'Segoe UI'; font-size:13px; }
QMainWindow, QDialog { background:#101722; }
QLabel#brand { font-size:24px; font-weight:700; color:#f5f8fc; }
QLabel#eyebrow { color:#54d6ba; font-size:11px; font-weight:700; }
QLabel#muted { color:#8d9dae; }
QLabel#metric { font-size:19px; font-weight:600; color:#e9f3ff; padding:12px; background:#192433; border-radius:6px; }
QPushButton { background:#26354a; border:1px solid #37485e; padding:9px 14px; border-radius:5px; }
QPushButton:hover { background:#344961; border-color:#54d6ba; }
QPushButton:focus { border:1px solid #78e8d0; }
QPushButton#primary:enabled:hover { background:#7ee9d1; }
QPushButton#primary { background:#54d6ba; color:#09241f; border:none; font-weight:700; }
QPushButton:disabled, QPushButton#primary:disabled { color:#627084; background:#192330; border:1px solid #283344; }
QLineEdit, QComboBox, QPlainTextEdit { background:#0c121c; border:1px solid #314155; border-radius:4px; padding:7px; selection-background-color:#246e63; }
QPlainTextEdit { font-family:'Consolas'; font-size:12px; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border:1px solid #54d6ba; }
QToolTip { background:#26354a; color:#f5f8fc; border:1px solid #54d6ba; padding:6px; }
QTreeWidget { background:#131e2b; alternate-background-color:#192636; border:1px solid #314155; border-radius:6px; padding:4px; }
QTreeWidget::item { padding:9px 6px; border-bottom:1px solid #233244; }
QTreeWidget::item:selected { background:#20534b; color:#ffffff; }
QHeaderView::section { background:#223044; color:#b7c8da; border:none; padding:10px 8px; font-weight:600; }
QSplitter::handle { background:#26354a; width:3px; }
QListWidget { background:#16202d; border:1px solid #354255; border-radius:8px; padding:14px; }
QListWidget::item { background:#222e3e; border:2px solid #37485c; border-radius:5px; margin:4px; padding:5px; }
QListWidget::item:selected { background:#183f3b; border:2px solid #5ce4c5; }
QTabWidget::pane { border:1px solid #2b394a; border-radius:6px; }
QTabBar::tab { background:#182331; color:#aebed0; padding:12px 16px; border-bottom:3px solid #182331; }
QTabBar::tab:hover { background:#243448; color:#f5f8fc; }
QTabBar::tab:selected { color:#79ecd2; background:#233143; border-bottom:3px solid #54d6ba; }
QGroupBox { border:1px solid #304155; border-radius:6px; margin-top:16px; padding-top:20px; font-weight:600; }
QGroupBox::title { subcontrol-origin:margin; left:12px; color:#96a8bb; }
QCheckBox { spacing:8px; }
QCheckBox::indicator { width:14px; height:14px; border:1px solid #8d9dae; border-radius:3px; background:#0c121c; }
QCheckBox::indicator:checked { background:#54d6ba; border-color:#54d6ba; }
QCheckBox::indicator:disabled { border-color:#37485e; }
QScrollBar:vertical { background:#121d2a; width:12px; }
QScrollBar::handle:vertical { background:#34465e; min-height:25px; }
QScrollBar:horizontal { background:#121d2a; height:12px; }
QScrollBar::handle:horizontal { background:#34465e; min-width:25px; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
"""


class Worker(QThread):
    success = Signal(object)
    failure = Signal(str)
    log = Signal(str)

    def __init__(self, operation, service):
        super().__init__()
        self.operation, self.service = operation, service

    def run(self):
        previous = self.service.log
        self.service.log = self.log.emit
        try: self.success.emit(self.operation())
        except Exception as error: self.failure.emit(str(error))
        finally: self.service.log = previous


class PortDelegate(QStyledItemDelegate):
    """Paint each interface as a small jack with a link LED and native identifier."""
    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(3, 3, -3, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.setBrush(QColor("#183f3b" if selected else "#202c3b"))
        painter.setPen(QPen(QColor("#5ce4c5" if selected else "#3b4c61"), 2 if selected else 1))
        painter.drawRoundedRect(rect, 6, 6)
        lines = index.data().split("\n")
        color = index.data(Qt.ItemDataRole.ForegroundRole).color()
        painter.setPen(QColor("#e7eef7"))
        font = QFont("Segoe UI", 9)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QRectF(rect.left() + 9, rect.top() + 4, rect.width() - 16, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, lines[0])
        jack = QRectF(rect.left() + 10, rect.top() + 30, 40, 31)
        painter.setBrush(QColor("#0a1019"))
        painter.setPen(QPen(QColor("#657283"), 2))
        painter.drawRoundedRect(jack, 2, 2)
        painter.setPen(QPen(QColor("#c7a75d"), 2))
        for pin in range(8):
            x = jack.left() + 6 + pin * 4
            painter.drawLine(int(x), int(jack.top() + 3), int(x), int(jack.top() + 11))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QRectF(rect.left() + 60, rect.top() + 34, 6, 6))
        painter.setPen(color)
        font.setBold(False)
        font.setPointSize(8)
        painter.setFont(font)
        painter.drawText(QRectF(rect.left() + 60, rect.top() + 45, rect.width() - 64, 16), Qt.AlignmentFlag.AlignLeft, lines[2])
        painter.setPen(QColor("#9fb0c3"))
        painter.drawText(rect.adjusted(10, 68, -6, -3), Qt.AlignmentFlag.AlignLeft, lines[3] if len(lines) > 3 else "")
        painter.restore()


class PortEditor(QDialog):
    def __init__(self, names, device, store, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Configure selected ports")
        self.resize(580, 700)
        self.store = store
        self.capabilities = device.capabilities
        layout = QVBoxLayout(self)
        title = QLabel(f"Configure {len(names)} port{'s' if len(names) != 1 else ''}")
        title.setObjectName("brand")
        layout.addWidget(title)
        hint = QLabel("Check a field to change it. Mode/VLAN edits may update related memberships; review the exact CLI.\nProfiles set behavior; choose VLAN IDs for this network explicitly.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        platform_hint = QLabel(device.platform + "\nUnavailable fields are disabled for this driver.")
        platform_hint.setWordWrap(True)
        layout.addWidget(platform_hint)
        self.profiles = PROFILES | store.profiles()
        profile_row = QHBoxLayout()
        self.profile = QComboBox()
        self.profile.addItems(["Choose a profile…"] + list(self.profiles))
        profile_row.addWidget(self.profile)
        profile_row.addWidget(button("Load profile", self.load_profile))
        layout.addLayout(profile_row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        form = QFormLayout(panel)
        self.fields = {}
        choices = {
            "enabled": ["Enabled", "Disabled"], "mode": ["access", "trunk"],
            "poe": ["auto", "never"], "speed": ["auto", "10", "100", "1000"],
            "duplex": ["auto", "full", "half"], "portfast": ["default", "enabled", "disabled"],
            "bpduguard": ["default", "enabled", "disabled"],
        }
        labels = {"description": "Description", "enabled": "Administrative state", "mode": "Switchport mode",
                  "access_vlan": "Access VLAN", "voice_vlan": "Voice VLAN (0 = remove)", "native_vlan": "Native VLAN",
                  "allowed_vlans": "Allowed VLANs", "poe": "PoE", "speed": "Speed (Mbps)", "duplex": "Duplex",
                  "portfast": "PortFast", "bpduguard": "BPDU Guard"}
        first = device.ports[names[0]].config
        for key, label in labels.items():
            check = QCheckBox(label)
            editor = QComboBox() if key in choices else QLineEdit()
            if key in choices: editor.addItems(choices[key])
            self.fields[key] = (check, editor)
            self.set_value(key, first[key])
            values = {str(device.ports[name].config[key]) for name in names}
            if len(values) > 1:
                check.setText(label + " • mixed")
                editor.setToolTip("Selected ports have different values. Check this field to replace them all.")
            editor.setEnabled(False)
            check.toggled.connect(editor.setEnabled)
            if key not in device.capabilities:
                check.setEnabled(False)
                check.setText(label + " (unavailable)")
                check.setToolTip("Not implemented for this platform; no substitute command will be sent.")
            form.addRow(check, editor)
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        layout.addWidget(button("Save checked fields as custom profile…", self.save_profile))
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#ffb071")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        stage = buttons.addButton("Stage changes", QDialogButtonBox.ButtonRole.AcceptRole)
        stage.clicked.connect(self.validate_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def set_value(self, key, value):
        editor = self.fields[key][1]
        text = ("Enabled" if value else "Disabled") if key == "enabled" else str(value)
        if isinstance(editor, QComboBox): editor.setCurrentText(text)
        else: editor.setText(text)

    def patch(self):
        result = {}
        for key, (check, editor) in self.fields.items():
            if not check.isChecked(): continue
            value = editor.currentText() if isinstance(editor, QComboBox) else editor.text().strip()
            if key == "enabled": value = value == "Enabled"
            elif key in ("access_vlan", "voice_vlan", "native_vlan"): value = int(value)
            result[key] = value
        return result

    def validate_accept(self):
        try:
            if not self.patch(): raise ValueError("Check at least one field to change.")
            self.accept()
        except ValueError as error: self.error.setText(str(error))

    def load_profile(self):
        patch = self.profiles.get(self.profile.currentText())
        if not patch: return
        for key, (check, editor) in self.fields.items():
            check.setChecked(key in patch and key in self.capabilities)
            if key in patch and key in self.capabilities: self.set_value(key, patch[key])
        skipped = sorted(set(patch) - self.capabilities)
        self.error.setText("Profile fields unavailable on this platform: " + ", ".join(skipped) if skipped else "")

    def save_profile(self):
        try:
            patch = self.patch()
            if not patch: raise ValueError("Select fields before saving a profile.")
            name, ok = QInputDialog.getText(self, "Custom profile", "Profile name:")
            if ok and name.strip():
                self.store.save_profile(name.strip(), patch)
                self.profiles[name.strip()] = patch
                if self.profile.findText(name.strip()) < 0: self.profile.addItem(name.strip())
        except ValueError as error: self.error.setText(str(error))


def button(text, action, primary=False):
    widget = QPushButton(text)
    widget.clicked.connect(action)
    if primary: widget.setObjectName("primary")
    return widget


class Window(QMainWindow):
    device_read = Signal(object, object)

    def __init__(self, store, *, allow_simulation=False, auto_connect=False):
        super().__init__()
        self.store = store
        self.allow_simulation = allow_simulation
        self.service = None
        self.device = None
        self.changes = ChangeSet()
        self.busy = False
        self.workers = []
        self.auto = AutoConnect(store.setting("ignored_ports", []))
        self.broker = LoginBroker(self, LoginBook(store))
        self.attempt = self.probe = self.polling = self.live_port = self.parked = self.identity = None
        self.link_check = None
        self.reading = False
        self.ready_text = ""
        self.device_read.connect(self.first_view)
        self.last_activity = 0
        self.closing = False
        self.setWindowTitle(f"Network Provisioning Studio • {__version__}")
        self.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "app.ico")))
        self.resize(1440, 990)
        self.setMinimumSize(1100, 740)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(26, 22, 26, 18)
        heading = QHBoxLayout()
        heading.addWidget(label("Network Provisioning Studio", "brand"))
        heading.addStretch()
        heading.addWidget(label(f"v{__version__}  /  RELEASE CANDIDATE", "eyebrow"))
        layout.addLayout(heading)
        layout.addWidget(label("01  Connect & discover     /     02  Stage configuration     /     03  Review & apply     /     04  Verify", "muted"))
        connection = QHBoxLayout()
        self.source = QComboBox()
        self.source.setMinimumContentsLength(24)
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        if allow_simulation: self.source.addItem("Simulated switch • test fixture", None)
        else: self.source.addItem("Select a COM port", None)
        self.baud = QComboBox()
        self.baud.addItems(["Auto", "9600", "19200", "38400", "57600", "115200"])
        self.scan_button = button("Rescan", self.scan_ports)
        self.connect_button = button("Connect", self.connect_device, True)
        self.terminal_button = button("Raw console…", self.open_terminal)
        self.refresh_button = button("Refresh state", self.refresh)
        self.disconnect_button = button("Disconnect", self.disconnect_device)
        self.auto_check = QCheckBox("Connect automatically")
        self.auto_check.setToolTip("Try USB console cables as they are plugged in. Connecting only reads from the device.")
        self.auto_check.setChecked(auto_connect and store.setting("auto_connect", True))
        self.auto_check.toggled.connect(self.auto_toggled)
        self.ignore_button = button("Ignore port", self.toggle_ignore)
        self.ignore_button.setToolTip("Never open this adapter automatically. You can still connect to it yourself.")
        for widget in (QLabel("COM port"), self.source, QLabel("Baud rate"), self.baud, self.scan_button, self.connect_button, self.disconnect_button, self.terminal_button, self.refresh_button): connection.addWidget(widget)
        connection.addStretch()
        self.session = label("OFFLINE", "eyebrow")
        connection.addWidget(self.session)
        self.switch_header = QWidget()
        switch_layout = QVBoxLayout(self.switch_header)
        switch_layout.setContentsMargins(0, 0, 0, 0)
        switch_layout.addLayout(connection)
        self.connection_activity = Activity()
        switch_layout.addWidget(self.connection_activity)
        layout.addWidget(self.switch_header)
        platform_row = QHBoxLayout()
        platform_row.addWidget(QLabel("Platform"))
        self.platform = QComboBox()
        self.platform.addItem("Auto-detect device OS", "auto")
        for ident, cls in DRIVERS.items(): self.platform.addItem(cls.label, ident)
        for ident, cls in EQUIPMENT.items(): self.platform.addItem(cls.label, ident)
        platform_row.addWidget(self.platform)
        platform_row.addWidget(self.auto_check)
        platform_row.addWidget(self.ignore_button)
        platform_row.addWidget(label("New drivers are experimental. The device OS must match the selected platform.", "muted"), 1)
        switch_layout.addLayout(platform_row)
        self.metrics = label("Plug in a console cable, or select a COM port and connect", "metric")
        switch_layout.addWidget(self.metrics)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        workspace = QWidget()
        work = QVBoxLayout(workspace)
        toolbar = QHBoxLayout()
        self.view = QComboBox()
        self.view.addItems(["Front panel", "Group by VLAN", "Group by link state"])
        self.view.currentIndexChanged.connect(self.render_ports)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by port, description, VLAN, neighbor or MAC address")
        self.search.textChanged.connect(lambda text: (self.render_ports(), text and self.ports.reveal_match()))
        toolbar.addWidget(self.view)
        toolbar.addWidget(self.search, 1)
        self.wizard_button = button("Provisioning wizard…", self.open_switch_wizard, True)
        toolbar.addWidget(self.wizard_button)
        work.addLayout(toolbar)
        self.chassis = label("FRONT PANEL  /  no device", "eyebrow")
        work.addWidget(self.chassis)
        splitter = QSplitter()
        self.ports = PortPanel(PortDelegate(self))
        self.ports.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ports.customContextMenuRequested.connect(self.port_menu)
        self.ports.itemSelectionChanged.connect(self.selection_changed)
        self.ports.itemDoubleClicked.connect(lambda _: self.configure())
        splitter.addWidget(self.ports)
        detail_panel = QWidget()
        details_layout = QVBoxLayout(detail_panel)
        details_layout.addWidget(label("PORT INSPECTOR", "eyebrow"))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("Select a port to inspect its configuration, link state and staged changes.")
        details_layout.addWidget(self.details)
        self.configure_button = button("Configure selection…", self.configure, True)
        details_layout.addWidget(self.configure_button)
        splitter.addWidget(detail_panel)
        splitter.setSizes([1010, 300])
        work.addWidget(splitter, 1)
        work.addWidget(label("Green: linked   |   Dark: no link   |   Crossed: disabled   |   Amber !: error   |   T: trunk   |   Blue dot: neighbor known   |   Yellow corner: staged   |   Ctrl, Shift or drag to select", "muted"))
        work.addWidget(label("Port positions are inferred from interface names, not from a drawing of this model. One socket with two names appears twice.", "muted"))
        staged = QHBoxLayout()
        self.pending = QLabel("No staged changes")
        staged.addWidget(self.pending, 1)
        self.vlan_button = button("Create / rename VLAN…", self.create_vlan)
        self.clear_button = button("Discard staged", self.clear_changes)
        self.preview_button = button("Review and apply…", self.preview_changes, True)
        self.startup_button = button("Save to startup…", self.save_startup)
        for widget in (self.vlan_button, self.startup_button, self.clear_button, self.preview_button): staged.addWidget(widget)
        work.addLayout(staged)
        from .equipment_ui import EquipmentView
        self.equipment = EquipmentView()
        self.equipment.requested.connect(self.equipment_action)
        self.equipment.wanted.connect(self.equipment_details)
        self.workspaces = QStackedWidget(); self.workspaces.addWidget(workspace); self.workspaces.addWidget(self.equipment)
        self.tabs.addTab(self.workspaces, "Device workspace")
        console = QWidget()
        console_layout = QVBoxLayout(console)
        console_layout.addWidget(label("Live commands and responses. Terminal commands bypass modeled verification; refresh after manual edits.", "muted"))
        self.transcript = QPlainTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setFont(QFont("Consolas", 10))
        self.transcript.document().setMaximumBlockCount(15000)
        console_layout.addWidget(self.transcript)
        raw_row = QHBoxLayout()
        self.raw = QLineEdit()
        self.raw.setPlaceholderText("One native CLI command (privileged session; interactive prompts unsupported)")
        self.raw.returnPressed.connect(self.raw_command)
        raw_row.addWidget(self.raw)
        self.send_button = button("Send command", self.raw_command)
        raw_row.addWidget(self.send_button)
        console_layout.addLayout(raw_row)
        self.tabs.addTab(console, "Console / activity")
        self.inventory = QPlainTextEdit()
        self.inventory.setReadOnly(True)
        self.inventory.setPlaceholderText("Connect a switch to view its discovered inventory and native device responses.")
        self.tabs.addTab(self.inventory, "Inventory / discovery")
        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.tabs.addTab(self.history, "Backups / history")
        from .provisioning.ui import ProvisioningPane
        self.provisioning = ProvisioningPane(store, self, allow_simulation=allow_simulation)
        self.tabs.addTab(self.provisioning, "Routers / firewalls")
        from .firewall_api.ui import APIPane
        self.firewall_api = APIPane(store, self, allow_simulation=allow_simulation)
        self.tabs.addTab(self.firewall_api, "Firewall APIs")
        self.firewall_api.history_changed.connect(self.update_history)
        from .inventory_ui import InventoryPane
        self.saved_devices = InventoryPane(store, self)
        self.saved_devices.connect_requested.connect(self.load_saved_connection)
        self.saved_devices.capture_requested.connect(self.capture_lab_evidence)
        self.tabs.addTab(self.saved_devices, "Saved devices")
        self.tabs.currentChanged.connect(self.show_header)
        self.provisioning.controls_changed.connect(self.update_controls)
        self.provisioning.history_changed.connect(self.update_history)
        self.provisioning.history_changed.connect(lambda: setattr(self, "last_activity", time.monotonic()))
        self.status = label("Ready. Select the connection settings for your device.", "muted")
        layout.addWidget(self.status)
        self.update_history()
        self.update_controls()
        self.source.currentIndexChanged.connect(self.update_controls)
        if not allow_simulation: self.scan_ports()
        self.poll_timer = QTimer(self); self.poll_timer.setInterval(2000); self.poll_timer.timeout.connect(self.poll_ports)
        self.link_timer = QTimer(self); self.link_timer.setInterval(10000); self.link_timer.timeout.connect(self.check_link)
        if auto_connect: self.poll_timer.start(); self.link_timer.start()

    def show_header(self, _=None):
        """The connection bar belongs to the switch pages, and to a router reached over the console."""
        current = self.tabs.currentWidget()
        shown = current not in (self.provisioning, self.firewall_api, self.saved_devices)
        self.switch_header.setVisible(shown or current is self.provisioning and self.provisioning.on_console)
        self.status.setVisible(shown)

    def leave_router(self, reason="The console session ended."):
        if self.provisioning.on_console: self.provisioning.release(reason); self.show_header()

    def poll_ports(self):
        if self.polling or self.closing: return
        scan = self.polling = PortScan()
        scan.found.connect(self.ports_seen)
        def finished(): self.polling = None; scan.deleteLater()
        scan.finished.connect(finished)
        scan.start()

    def ports_seen(self, ports):
        """React to plugged and unplugged cables. Changes seen mid-operation are handled once it ends."""
        present = {port.device for port in ports}
        for active in (self.attempt, self.probe):
            if active and active.port not in present: active.transport.cancel()
        if self.busy or self.closing or QApplication.activeModalWidget() or self.provisioning.on_console and self.provisioning.busy: return
        added, removed = self.auto.update(ports)
        if added or removed: self.fill_sources(ports)
        if any(port.device == self.live_port for port in removed): self.disconnected(f"{self.live_port} was unplugged.")
        elif removed and self.device is None and not self.provisioning.on_console: self.connection_activity.end("Console cable unplugged. Plug one in to connect.")
        self.try_next()

    def fill_sources(self, ports):
        from .inventory import DeviceProfile
        selected = self.source.currentData()
        profiles = [(self.source.itemText(i), self.source.itemData(i)) for i in range(self.source.count()) if isinstance(self.source.itemData(i), DeviceProfile)]
        self.source.clear()
        self.source.addItem("Select a COM port" if ports else "No COM ports detected", None)
        for port in ports: self.source.addItem(f"{port.device} — {port.description}", port.device)
        for title, profile in profiles: self.source.addItem(title, profile)
        index = self.source.findData(selected) if selected is not None else -1
        self.source.setCurrentIndex(max(index, 0))

    def new_transport(self, port, baud, timeout=30):
        key = self.auto.ports[port].key if port in self.auto.ports else port
        transport = SerialTransport(port, baud, timeout=timeout, preferred=self.store.setting("bauds", {}).get(key),
                                    login=lambda request: self.broker.ask(request, transport.stopped.is_set))
        return transport

    def try_next(self):
        """Look for a device on the next waiting port without blocking the controls."""
        if not self.auto_check.isChecked() or self.busy or self.probe or self.closing or self.device or self.provisioning.on_console or self.changes.ports or self.changes.vlans: return
        port = self.auto.next_port(time.monotonic())
        if port is None: return
        transport = self.new_transport(port.device, None)
        probe = self.probe = SimpleNamespace(port=port.device, transport=transport, task=Task(transport.find))
        self.connection_activity.text.setText(f"Looking for a device on {port.device}…")
        def done(_, error):
            if self.probe is not probe: transport.close(); return
            self.probe = None
            if error is None and not self.busy and not self.closing:
                self.source.setCurrentIndex(self.source.findData(port.device))
                self.platform.setCurrentIndex(0)
                self.begin_attempt(port.device, transport, "auto", True)
                return
            transport.close()
            if transport.stopped.is_set() or error is None: return
            self.auto.silent(port.device, time.monotonic())
            self.connection_activity.text.setText(f"No device answering on {port.device} yet. Checking again every 15 seconds." if transport.no_reply else f"{error} Trying again every 15 seconds.")
        probe.task.done.connect(done)
        self.start_background(probe.task)

    def start_background(self, task):
        self.workers.append(task)
        def finished(): self.workers.remove(task); task.deleteLater()
        task.finished.connect(finished)
        task.start()

    def stop_probe(self):
        """Release the port before the user opens it."""
        if self.probe:
            probe, self.probe = self.probe, None
            probe.transport.cancel(); probe.task.wait(3500); probe.transport.close()

    def begin_attempt(self, port, transport, driver_id, automatic):
        if self.service: self.service.transport.close()
        self.live_port = None
        self.broker.reset()
        self.attempt = SimpleNamespace(port=port, transport=transport, automatic=automatic)
        self.service = Service(transport, self.store, driver_id=driver_id)
        self.session.setText("CONNECTING")
        self.run_device(f"Connecting to {port}…", self.service.connect, self.discovered)

    def cancel_attempt(self):
        if self.attempt: self.connect_button.setEnabled(False); self.attempt.transport.cancel()

    def disconnected(self, reason):
        """End the session, keeping staged changes for the same device."""
        port, self.live_port = self.live_port, None
        if self.service: self.service.transport.close()
        if self.identity and (self.changes.ports or self.changes.vlans): self.parked = (self.identity, self.changes)
        self.leave_router(reason)
        self.service = self.device = self.identity = None
        self.changes = ChangeSet()
        if port: self.auto.release(port)
        self.session.setText("OFFLINE")
        self.chassis.setText("FRONT PANEL  /  no device")
        self.metrics.setText("Plug in a console cable, or select a COM port and connect")
        self.inventory.clear()
        self.render_ports()
        self.pending.setText("No staged changes")
        kept = " Staged changes are kept until it returns." if self.parked else ""
        self.connection_activity.end(reason + kept); self.status.setText(reason + kept)
        self.update_controls()

    def disconnect_device(self):
        if self.busy or not self.service: return
        port = self.live_port
        self.disconnected("Disconnected. Click Connect to return.")
        if port: self.auto.hold(port)

    def device_identity(self, device):
        return device.driver_id, device.hostname, device.model, get_driver(device.driver_id).normalize_config(device.running)

    def restore_parked(self):
        """Staged changes return only to a device whose identity and configuration are unchanged."""
        if not self.parked or self.parked[0][:3] != self.identity[:3]: return ""
        (identity, changes), self.parked = self.parked, None
        if identity != self.identity: return " Earlier staged changes were dropped because the configuration has changed."
        self.changes = changes
        return " Your staged changes were restored."

    def check_link(self):
        """Notice a cable moved to another device. Stops when unused so the device can log itself out."""
        if self.link_check or self.busy or self.closing or not self.live_port or not (self.device or self.provisioning.on_console and not self.provisioning.busy) or time.monotonic() - self.last_activity > 600: return
        service = self.service
        task = self.link_check = Task(service.transport.alive)
        def done(alive, _):
            self.link_check = None
            if not alive and self.service is service and not self.busy and not self.provisioning.busy and not QApplication.activeModalWidget():
                self.disconnected("The device stopped answering, or the cable was moved.")
        task.done.connect(done)
        self.start_background(task)

    def auto_toggled(self, on):
        self.store.set_setting("auto_connect", on)
        if not on: self.stop_probe()
        self.connection_activity.text.setText("Automatic connection is on. Plug in a console cable." if on else "Automatic connection is off.")

    def toggle_ignore(self):
        port = self.auto.ports.get(self.source.currentData()) if isinstance(self.source.currentData(), str) else None
        if port is None: return
        ignoring = port.key not in self.auto.ignored
        self.auto.ignore(port.key, ignoring)
        self.store.set_setting("ignored_ports", sorted(self.auto.ignored))
        if ignoring and self.probe and self.probe.port == port.device: self.stop_probe()
        self.connection_activity.text.setText(f"{port.device} will {'no longer' if ignoring else 'now'} be tried automatically.")
        self.update_controls()

    def show_terminal(self, port, baud, notice):
        if self.closing: return
        if self.busy:
            QTimer.singleShot(50, lambda: self.show_terminal(port, baud, notice))
            return
        from .terminal import TerminalDialog
        TerminalDialog(port, baud, self, notice).exec()
        self.connection_activity.end("Console closed. Click Connect when the device is ready.")

    def scan_ports(self):
        if self.busy: return
        self.busy = True
        self.connection_activity.begin("Scanning for serial ports…")
        self.scan_button.setText("Scanning…")
        self.update_controls()
        scan = PortScan(); self.workers.append(scan)
        def found(ports):
            self.fill_sources(ports)
            # While the poll timer runs it owns plug and unplug events.
            if not self.poll_timer.isActive(): self.auto.update(ports)
            message = (f"Found {len(ports)} COM port(s). Select a port, then connect." if ports else "No COM ports detected. Check the console cable and USB serial driver in Windows Device Manager, then Rescan.")
            self.connection_activity.end(message)
        def failed(message):
            self.fill_sources([]); self.source.setItemText(0, "Port scan failed")
            self.connection_activity.end("Port scan failed: " + message + ". Check Windows Device Manager and retry Rescan.")
        scan.found.connect(found); scan.failed.connect(failed)
        scan.finished.connect(lambda: self.scan_button.setText("Rescan"))
        scan.finished.connect(lambda: self.worker_finished(scan))
        scan.start()

    def run(self, text, operation, callback):
        if self.busy: return
        self.busy = True
        self.last_activity = time.monotonic()
        self.status.setText(text)
        self.connection_activity.begin(text)
        self.update_controls()
        worker = Worker(operation, self.service)
        self.workers.append(worker)
        worker.log.connect(self.transcript.appendPlainText)
        worker.log.connect(self.connection_activity.stage)
        worker.success.connect(callback)
        worker.failure.connect(self.failure)
        worker.finished.connect(lambda: self.worker_finished(worker))
        worker.start()

    def run_device(self, text, operation, callback):
        """Show the device as soon as it is read, then add what is connected to it."""
        service = self.service
        def both():
            result = operation()
            self.device_read.emit(callback, result)
            device = result[0] if isinstance(result, tuple) else result
            return device, service.read_connected(device)
        self.run(text, both, self.connected_read)

    def first_view(self, callback, result):
        self.reading = True
        callback(result)
        self.connection_activity.begin("Reading what is connected to each port. You can look around meanwhile…")

    def connected_read(self, result):
        device, found = result
        self.reading = False
        if isinstance(device, RouterSession): self.connection_activity.end(self.ready_text); return
        if device is not self.device or self.closing: return
        if isinstance(device, Equipment): self.connection_activity.end(self.ready_text); return
        if found.lost:
            port = self.live_port
            self.disconnected("The device stopped answering while its neighbors were being read.")
            if port: self.auto.hold(port)
            return
        attach(device, found.links)
        device.evidence |= found.outputs
        self.show_device(device)
        note = " Neighbors and addresses are incomplete: " + found.problem if found.problem else ""
        self.connection_activity.end(self.ready_text + note)

    def worker_finished(self, worker):
        self.workers.remove(worker)
        worker.deleteLater()
        self.busy = self.reading = False
        self.connection_activity.end()
        self.update_controls()
        if self.closing: QTimer.singleShot(0, self.close)

    def attempt_failed(self, message):
        """A serial connection attempt ended without a session. Returns True if fully handled quietly."""
        attempt, self.attempt = self.attempt, None
        transport, service = attempt.transport, self.service
        self.service = self.device = None
        self.changes = ChangeSet()
        self.session.setText("OFFLINE")
        if transport.hostname:
            problem = self.broker.connected(transport.hostname)
            if problem: message += " " + problem
        self.auto.hold(attempt.port)
        if transport.stopped.is_set() or message.startswith("Login cancelled"):
            self.connection_activity.end("Connection cancelled. Click Connect to try again."); self.status.setText("Connection cancelled.")
            return True
        unknown = transport.hostname and service.driver is None and not service.routed
        if transport.console_required or unknown:
            if unknown: message = f"{transport.hostname} answered, but its system is not supported for visual editing yet. You can use it here as a live terminal."
            self.transcript.appendPlainText(message)
            self.connection_activity.end(message); self.status.setText(message)
            QTimer.singleShot(0, lambda: self.show_terminal(attempt.port, transport.baud, message))
            return True
        if attempt.automatic:
            self.transcript.appendPlainText("ERROR: " + message)
            if transport.no_reply: self.auto.release(attempt.port); self.auto.silent(attempt.port, time.monotonic())
            self.connection_activity.end(f"Could not finish connecting to {attempt.port}: {message} " + ("Trying again every 15 seconds." if transport.no_reply else "Click Connect to try again."))
            self.status.setText("Not connected.")
            return True
        return False

    def failure(self, message):
        if self.attempt and self.attempt_failed(message): return
        if self.live_port: self.auto.hold(self.live_port)
        self.connection_activity.end("Failed: " + message + " Check the port, baud rate and console login in Raw console, then reconnect.")
        self.status.setText("Operation failed — inspect console and refresh before editing.")
        self.transcript.appendPlainText("ERROR: " + message)
        self.device = None
        self.render_ports()
        self.metrics.setText("Device state unavailable — reconnect or refresh")
        self.update_history()
        QMessageBox.critical(self, "Operation failed", message)

    def update_controls(self):
        router = self.provisioning.on_console
        available = self.device is not None and not self.busy
        for widget in (self.source, self.baud, self.platform, self.scan_button, self.connect_button, self.terminal_button): widget.setEnabled(not self.busy)
        valid_source = self.source.currentData() is not None or self.allow_simulation
        cancellable = self.busy and self.attempt is not None and not self.attempt.transport.stopped.is_set()
        self.connect_button.setText("Cancel" if self.busy and self.attempt else "Connect")
        self.connect_button.setEnabled(cancellable or (not self.busy and valid_source))
        self.disconnect_button.setEnabled(self.service is not None and not self.busy)
        port = self.auto.ports.get(self.source.currentData()) if isinstance(self.source.currentData(), str) else None
        self.ignore_button.setEnabled(port is not None and not self.busy)
        self.ignore_button.setText("Stop ignoring" if port and port.key in self.auto.ignored else "Ignore port")
        self.terminal_button.setEnabled(not self.busy and self.source.currentData() is not None)
        self.refresh_button.setEnabled(self.service is not None and not self.busy)
        self.equipment.setEnabled(available)
        for widget in (self.vlan_button, self.wizard_button): widget.setEnabled(available)
        for widget in (self.ports, self.view, self.search): widget.setEnabled(available or (self.device is not None and self.reading))
        self.configure_button.setEnabled(available and bool(self.ports.selectedItems()))
        self.preview_button.setEnabled(available and bool(self.changes.ports or self.changes.vlans))
        self.startup_button.setEnabled(available and self.service is not None and self.service.driver is not None and bool(self.service.driver.save_command))
        self.clear_button.setEnabled(not self.busy and bool(self.changes.ports or self.changes.vlans))
        self.send_button.setEnabled(self.service is not None and not self.busy and not router)
        self.raw.setEnabled(self.service is not None and not self.busy and not router)
        if router and self.provisioning.busy:
            for widget in (self.source, self.baud, self.platform, self.scan_button, self.connect_button, self.terminal_button, self.disconnect_button, self.refresh_button): widget.setEnabled(False)

    def connect_device(self):
        if self.busy: self.cancel_attempt(); return
        self.stop_probe()
        if self.source.currentData() is None and not self.allow_simulation:
            self.connection_activity.text.setText("Select a detected COM port first. If none are listed, check the cable and driver, then Rescan.")
            return
        if self.changes.ports or self.changes.vlans:
            if QMessageBox.question(self, "Change session", "Discard staged changes and connect?") != QMessageBox.StandardButton.Yes: return
        port = self.source.currentData()
        driver_id = self.platform.currentData()
        from .inventory import DeviceProfile
        if isinstance(port, DeviceProfile):
            from .provisioning.transport import SSHTransport
            if driver_id != port.platform:
                QMessageBox.warning(self, "Platform mismatch", "The selected platform must match the saved SSH device. Load its connection again.")
                return
            types = {"cisco_ios": "cisco_ios", "cisco_nxos": "cisco_nxos", "arista_eos": "arista_eos", "aruba_cx": "aruba_aoscx", "juniper_junos": "juniper_junos", "extreme_exos": "extreme_exos", "dell_os10": "dell_os10", "tplink_jetstream": "tplink_jetstream"} | {ident: cls.ssh for ident, cls in DRIVERS.items() if cls.ssh}
            try: credentials = self.saved_devices.inventory.connection_credentials(port) or {}
            except Exception as error:
                QMessageBox.warning(self, "Credential store unavailable", str(error))
                return
            if not credentials.get("password"):
                password, ok = QInputDialog.getText(self, "SSH password", "Password for " + port.username, QLineEdit.EchoMode.Password)
                if not ok: return
                credentials["password"] = password
            try: transport = SSHTransport(port.host, port.username, credentials["password"], types[driver_id], port.port, credentials.get("secret", ""), port.trust_file)
            except (ValueError, KeyError) as error:
                QMessageBox.warning(self, "Invalid SSH connection", str(error))
                return
        elif port: transport = self.new_transport(port, self.selected_baud(), 60 if driver_id == "juniper_junos" else 30)
        elif driver_id in ("auto", "cisco_ios"): transport = DemoTransport()
        else:
            from .vendor_demo import demo_transport
            try: transport = demo_transport(driver_id)
            except ValueError as error:
                QMessageBox.information(self, "No simulator", str(error))
                return
        self.leave_router()
        if self.service: self.service.transport.close()
        self.device = None
        self.changes = ChangeSet()
        self.live_port = None
        if isinstance(port, str) and hasattr(transport, "cancel"):
            self.auto.release(port)
            self.begin_attempt(port, transport, driver_id, False)
            return
        self.service = Service(transport, self.store, driver_id=driver_id)
        self.run_device("Connecting and discovering device…", self.service.connect, self.discovered)

    def selected_baud(self):
        return None if self.baud.currentText() == "Auto" else int(self.baud.currentText())

    def open_terminal(self):
        port = self.source.currentData()
        from .inventory import DeviceProfile
        if isinstance(port, DeviceProfile):
            QMessageBox.information(self, "Raw console", "Raw console uses a physical COM port. Select a serial port to open it.")
            return
        if not port:
            QMessageBox.information(self, "Raw console", "Select a physical COM port first. Check the cable and driver, then Rescan if none are listed.")
            return
        if QMessageBox.question(self, "Open manual console", "Open an unrestricted console on " + port + "?\nThis ends the managed session and discards staged changes. Manual edits bypass deployment review and verification.") != QMessageBox.StandardButton.Yes: return
        self.stop_probe(); self.auto.hold(port); self.leave_router()
        if self.service: self.service.transport.close()
        self.service = self.live_port = None
        self.device = None
        self.changes = ChangeSet()
        self.ports.clear()
        self.session.setText("MANUAL CONSOLE")
        self.update_controls()
        from .terminal import TerminalDialog
        key = self.auto.ports[port].key if port in self.auto.ports else port
        TerminalDialog(port, self.selected_baud() or self.store.setting("bauds", {}).get(key, 9600), self).exec()
        self.session.setText("OFFLINE — RECONNECT")
        self.metrics.setText("Manual console closed. Connect to rediscover device state.")
        self.pending.setText("No staged changes")
        self.details.clear()

    def router_opened(self, session):
        """Hand a router or firewall to its own workspace, with the console still open."""
        note = ""
        if self.attempt:
            attempt, self.attempt = self.attempt, None
            self.live_port = attempt.port
            key = self.auto.ports[attempt.port].key if attempt.port in self.auto.ports else attempt.port
            self.store.set_setting("bauds", self.store.setting("bauds", {}) | {key: attempt.transport.baud})
            problem = self.broker.connected(session.hostname)
            if problem: note = " " + problem
        self.device = self.identity = None
        self.changes = ChangeSet()
        self.render_ports()
        self.session.setText("LIVE SESSION")
        self.metrics.setText("   /   ".join(filter(None, (session.hostname, session.snapshot.model, session.service.driver.label))))
        self.ready_text = "Ready — " + session.hostname + "." + note
        self.connection_activity.end(self.ready_text)
        self.provisioning.adopt(session.service, session.snapshot)
        self.tabs.setCurrentWidget(self.provisioning); self.show_header()

    def discovered(self, device):
        if isinstance(device, RouterSession): self.router_opened(device); return
        self.device = device
        self.identity, note = self.device_identity(device), ""
        if self.attempt:
            attempt, self.attempt = self.attempt, None
            self.live_port = attempt.port
            key = self.auto.ports[attempt.port].key if attempt.port in self.auto.ports else attempt.port
            self.store.set_setting("bauds", self.store.setting("bauds", {}) | {key: attempt.transport.baud})
            note = self.restore_parked()
            problem = self.broker.connected(device.hostname)
            if problem: note += " " + problem
        self.ready_text = "Ready — " + device.hostname + ". Discovery completed; select ports to configure." + note
        self.connection_activity.end(self.ready_text)
        self.session.setText("SIMULATED SESSION" if self.service.transport.simulated else "LIVE SESSION")
        if isinstance(device, Equipment):
            self.ready_text = "Ready — " + device.hostname + "." + note
            self.connection_activity.end(self.ready_text)
            self.metrics.setText("   /   ".join((device.hostname, device.model, device.version)) + "    •    " + "    •    ".join(f"{title}: {len(rows)}" for title, rows in device.tables.items()))
            self.status.setText("State refreshed. " + "; ".join(device.warnings))
            self.show_device(device)
            return
        up = sum(port.status == "connected" for port in device.ports.values())
        self.metrics.setText(f"{device.hostname}   /   {device.model}   /   {device.version}    •    {up}/{len(device.ports)} linked    •    {len(device.vlans)} VLANs")
        self.status.setText("State refreshed. " + ("; ".join(device.warnings) if device.warnings else "Select ports to begin."))
        self.show_device(device)

    def show_device(self, device):
        if isinstance(device, Equipment):
            self.inventory.setPlainText(device.running)
            self.render_ports()
            return
        known = {(n.name, n.port) for port in device.ports.values() for n in port.neighbors}
        macs = {a.mac for port in device.ports.values() for a in port.addresses or ()}
        read = any(port.addresses is not None or port.neighbors for port in device.ports.values())
        self.chassis.setText(f"SWITCH PORTS  /  {device.model}  /  {device.platform}" + (f"  /  {len(known)} NEIGHBORS, {len(macs)} LEARNED ADDRESSES" if read else ""))
        self.inventory.setPlainText("\n\n".join(f"> {cmd}\n{output}" for cmd, output in device.evidence.items()))
        self.render_ports()

    def equipment_details(self, title, keys):
        if self.busy or not keys or not isinstance(self.device, Equipment): return
        def done(device):
            self.device = device
            self.show_device(device); self.connection_activity.end(self.ready_text); self.status.setText("Settings read.")
        device = self.device
        self.run_device("Reading settings…", lambda: self.service.details(device, title, keys), done)

    def equipment_action(self, action_id, keys):
        """Review one library action, then send it and read the device again."""
        if self.busy or not isinstance(self.device, Equipment): return
        from .equipment_ui import ActionReview
        action, value = next(a for a in self.device.actions if a.id == action_id), ""
        if action.prompt:
            title = action.label.rstrip("…")
            if action.choices:
                table = next(t for t in self.device.layout if t.title == action.table)
                now = next((row.get(action.prove, "") for row in self.device.tables[action.table] if row[table.key] in keys), "")
                value, ok = QInputDialog.getItem(self, title, action.prompt, action.choices, action.choices.index(now) if now in action.choices else 0, False)
            else: value, ok = QInputDialog.getText(self, title, action.prompt)
            if not ok: return
        try: plan = self.service.driver.plan(self.device, action_id, keys, value.strip())
        except ValueError as error:
            QMessageBox.warning(self, "Cannot make this change", str(error))
            return
        if ActionReview(plan, self.service.transport.simulated, self).exec() != QDialog.DialogCode.Accepted: return
        def done(device):
            self.discovered(device); self.update_history()
            self.connection_activity.end(action.label.rstrip("…") + (": done and confirmed." if plan.action.prove else ": sent. Check the equipment itself."))
        self.run(action.label.rstrip("…") + "…", lambda: self.service.act(plan), done)

    def refresh(self):
        if self.provisioning.on_console: self.provisioning.refresh(); return
        if self.service: self.run_device("Reading device state…", self.service.discover, self.discovered)

    def load_saved_connection(self, profile, credentials):
        if self.busy or self.provisioning.busy or self.firewall_api.busy:
            QMessageBox.information(self, "Operation in progress", "Wait for the active operation before loading another device.")
            return
        from .provisioning.drivers import DRIVERS as ROUTER_DRIVERS
        if profile.transport == "HTTPS API":
            if profile.platform not in ("sonicwall", "panos", "checkpoint"):
                QMessageBox.information(self, "API connection unavailable", "This API platform is not implemented yet.")
                return
            pane = self.firewall_api
            pane.platform.setCurrentIndex(pane.platform.findData({"panos": "panos_api", "sonicwall": "sonicos_api", "checkpoint": "checkpoint_api"}[profile.platform]))
            pane.mode.setCurrentText("HTTPS API"); pane.host.setText(profile.host); pane.port.setText(str(profile.port))
            pane.username.setText(profile.username); pane.password.setText(credentials.get("password", "")); pane.ca.setText(profile.trust_file)
            pane.vsys.setText(profile.api_context.get("vsys", "vsys1"))
            for key in ("domain", "layer", "package", "target"): getattr(pane, key).setText(profile.api_context.get(key, ""))
            self.tabs.setCurrentWidget(pane)
            return
        if profile.platform in ROUTER_DRIVERS and profile.transport == "SSH":
            pane = self.provisioning
            pane.platform.setCurrentIndex(pane.platform.findData(profile.platform))
            pane.mode.setCurrentText("SSH"); pane.host.setText(profile.host); pane.port.setText(str(profile.port))
            pane.username.setText(profile.username); pane.password.setText(credentials.get("password", "")); pane.secret.setText(credentials.get("secret", "")); pane.known_hosts.setText(profile.trust_file)
            self.tabs.setCurrentWidget(pane)
        elif profile.platform in DRIVERS:
            self.platform.setCurrentIndex(self.platform.findData(profile.platform))
            if profile.transport == "Serial":
                index = self.source.findData(profile.host)
                if index < 0: self.source.addItem(profile.name + " — " + profile.host, profile.host); index = self.source.count() - 1
            else:
                self.source.addItem(profile.name + " — SSH " + profile.host, profile); index = self.source.count() - 1
            self.source.setCurrentIndex(index); self.tabs.setCurrentIndex(0)
        else: QMessageBox.warning(self, "Unsupported connection", "This platform/connection combination is not supported.")

    def capture_lab_evidence(self):
        if self.busy or self.provisioning.busy or self.firewall_api.busy: return
        choices = {}
        if self.device and self.service: choices["Connected device: " + self.device.hostname] = (self.service, self.discovered, False)
        if self.provisioning.snapshot and self.provisioning.service:
            choices["Router / firewall: " + self.provisioning.snapshot.hostname] = (self.provisioning.service, self.provisioning.discovered, True)
        if not choices:
            QMessageBox.information(self, "Lab evidence", "Connect and discover a device first. Demo captures will be labeled simulated.")
            return
        choice, ok = QInputDialog.getItem(self, "Lab evidence", "Refresh and capture which connected session?", list(choices), 0, False)
        if not ok: return
        service, discovered, router = choices[choice]
        from .qualification import capture
        def operation():
            snapshot = service.discover() if router else service.discover_all()
            return snapshot, capture(self.store, snapshot, service.transport.simulated)
        def finished(result):
            snapshot, path = result
            discovered(snapshot)
            QMessageBox.information(self, "Evidence saved", "Discovery evidence saved to:\n" + str(path) + "\n\nProvisioning qualification remains pending. Review configuration secrets before sharing.")
        if router: self.provisioning.run(operation, finished)
        else: self.run("Refreshing lab evidence…", operation, finished)

    def render_ports(self):
        selected = {item.data(Qt.ItemDataRole.UserRole) for item in self.ports.selectedItems()}
        self.ports.clear()
        other = isinstance(self.device, Equipment)
        self.workspaces.setCurrentIndex(int(other))
        if other: self.equipment.show_device(self.device); self.update_controls(); return
        self.equipment.clear()
        if not self.device: return
        view = self.view.currentIndex()
        values = list(self.device.ports.values())
        members = panel_layout([port.name for port in values], self.device.driver_id)
        cells = {cell.name: (cell, group) for member in members for group in member.groups for cell in group.cells}
        group_name = (lambda port: "Trunks" if port.vlan == "trunk" else f"VLAN {port.vlan}") if view == 1 else (lambda port: port.status.capitalize())
        if view: values = [port for port in values if self.port_matches(port)]
        if view: values.sort(key=lambda port: (natural_key(group_name(port)), natural_key(port.name)))
        for port in values:
            pending = " *" if port.name in self.changes.ports else ""
            mode = "TRUNK" if port.vlan == "trunk" else f"VLAN {port.vlan}"
            detail = port.config["description"] or ", ".join(n.name for n in port.neighbors)
            item = QListWidgetItem(f"{short(port.name)}{pending}\n● {port.status}\n{mode}\n{detail[:19]}")
            item.setData(NAME, port.name)
            cell, group = cells[port.name]
            vlan = {"trunk": "T", "routed": "R"}.get(port.vlan, port.vlan if port.vlan.isdigit() else "")
            item.setData(JACK, dict(label=cell.label, vlan=vlan, status=port.status, uplink=group.uplink, bottom=cell.row == 1,
                                    pending=bool(pending), neighbor=bool(port.neighbors)))
            item.setForeground(QColor("#ffbc75" if port.status == "err-disabled" else "#63dfbd" if port.status == "connected" else "#9bacc0"))
            learned = f"\n{len({a.mac for a in port.addresses})} learned addresses" if port.addresses else ""
            item.setToolTip(f"{port.name}{' • ' + port.config['description'] if port.config['description'] else ''}\n{port.status} • {mode} • {port.speed} • PoE {port.poe} / {port.watts} W\nNeighbor: {port.neighbor}{learned}"
                            + ("\nStaged changes" if pending else "") + ("\nRead-only: routed, channel-group, or template port" if not port.manageable else ""))
            if not view and not self.port_matches(port): item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.ports.addItem(item)
            item.setSelected(port.name in selected and bool(item.flags()))
        if view: self.ports.show_cards([(name, len(list(ports))) for name, ports in groupby(values, key=group_name)])
        else: self.ports.show_panel(members)
        self.pending.setText(f"{len(self.changes.ports)} ports staged  •  {len(self.changes.vlans)} VLAN changes")
        self.selection_changed()

    def port_matches(self, port):
        needle = self.search.text().strip().lower()
        if not needle: return True
        words = [port.name, short(port.name), port.config["description"], port.vlan, port.status]
        for n in port.neighbors: words += [n.name, n.port, n.platform, n.address]
        if any(needle in word.lower() for word in words if word): return True
        digits = re.sub(r"[.:-]", "", needle)
        return len(digits) >= 4 and bool(re.fullmatch(r"[0-9a-f]+", digits)) and any(digits in re.sub(r"[.:-]", "", a.mac) for a in port.addresses or ())

    def connected_lines(self, port):
        """Describe what is plugged in, for the inspector."""
        lines = ["CONNECTED"]
        for n in port.neighbors:
            lines.append(n.name)
            lines += [f"  {title}: {value}" for title, value in (("Its port", n.port), ("Type", n.platform), ("Address", n.address)) if value]
        if not port.neighbors: lines.append(f"Neighbor: {port.neighbor}")
        if port.addresses is None: return lines + ["Learned addresses: not read"]
        lines.append(f"Learned addresses: {len({a.mac for a in port.addresses}) or 'none'}")
        lines += [f"  {a.mac}  VLAN {a.vlan or '?'}" + (f"  via {a.via}" if a.via else "") for a in port.addresses[:24]]
        if len(port.addresses) > 24: lines.append(f"  … and {len(port.addresses) - 24} more. All are listed under Inventory / discovery.")
        return lines

    def selection_changed(self):
        items = self.ports.selectedItems()
        if self.device and items:
            port = self.device.ports[items[0].data(Qt.ItemDataRole.UserRole)]
            lines = [f"{len(items)} port(s) selected", "", port.name, f"Link: {port.status}", f"Speed: {port.speed}",
                     f"PoE: {port.poe} / {port.watts} W", ""] + self.connected_lines(port) + ["", "CONFIGURATION"]
            lines.extend(f"{key}: {value}" for key, value in port.config.items())
            if port.name in self.changes.ports:
                lines += ["", "PENDING"] + [f"{key} → {value}" for key, value in self.changes.ports[port.name].items()]
            self.details.setPlainText("\n".join(lines))
        else: self.details.setPlainText("Select a port to inspect its configuration and operational state.")
        self.update_controls()

    def port_menu(self, pos):
        item = self.ports.itemAt(pos)
        if item and not item.isSelected():
            self.ports.clearSelection()
            item.setSelected(True)
        if self.ports.selectedItems(): self.configure()

    def configure(self):
        if self.busy or not self.device: return
        names = [item.data(Qt.ItemDataRole.UserRole) for item in self.ports.selectedItems()]
        if not names: return
        if any(not self.device.ports[name].manageable for name in names):
            QMessageBox.warning(self, "Read-only selection", "Routed, EtherChannel, and template-derived ports require manual configuration.")
            return
        editor = PortEditor(names, self.device, self.store, self)
        if editor.exec() == QDialog.DialogCode.Accepted:
            import copy
            candidate = copy.deepcopy(self.changes)
            for name in names: candidate.ports[name] = candidate.ports.get(name, {}) | editor.patch()
            try: get_driver(self.device.driver_id).commands(candidate, self.device)
            except ValueError as error:
                QMessageBox.warning(self, "Invalid changes", str(error))
                return
            self.changes = candidate
            self.render_ports()

    def create_vlan(self):
        number, ok = QInputDialog.getInt(self, "VLAN", "VLAN ID", 40, 1, 4094)
        if not ok: return
        name, ok = QInputDialog.getText(self, "VLAN", "VLAN name (letters, numbers, underscore, hyphen):")
        if not ok: return
        import copy
        candidate = copy.deepcopy(self.changes)
        candidate.vlans[number] = name.strip()
        try: get_driver(self.device.driver_id).commands(candidate, self.device)
        except ValueError as error:
            QMessageBox.warning(self, "Invalid VLAN", str(error))
            return
        self.changes = candidate
        self.render_ports()

    def open_switch_wizard(self):
        if self.busy or not self.device: return
        from .provisioning.wizard import ProvisioningWizard
        selected = [item.data(Qt.ItemDataRole.UserRole) for item in self.ports.selectedItems()]
        wizard = ProvisioningWizard("switch", self.device, self.changes, selected, self)
        if wizard.exec() == QDialog.DialogCode.Accepted and wizard.result is not None:
            self.changes = wizard.result
            self.render_ports()
            self.status.setText("Scenario staged. Review and apply to capture fresh state and approve commands.")

    def clear_changes(self):
        self.changes = ChangeSet()
        self.render_ports()
        self.update_controls()

    def preview_changes(self):
        self.run("Capturing current configuration and generating preview…", lambda: self.service.preview(self.changes), self.show_preview)

    def show_preview(self, preview):
        # Queue the modal review until the worker has finished, so apply can start a new worker.
        from PySide6.QtCore import QTimer
        if self.busy:
            QTimer.singleShot(50, lambda: self.show_preview(preview))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Review deployment")
        dialog.resize(880, 730)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Review native CLI", "brand"))
        layout.addWidget(QLabel(f"Target: {preview.device.hostname} • {preview.device.platform} • {'SIMULATED' if self.service.transport.simulated else 'LIVE SERIAL'}"))
        hint = QLabel("A before-backup is required before transmission. Errors stop deployment; partial changes are possible.\n" + preview.device.persistence)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        tabs = QTabWidget()
        for title, text in (("Exact commands", "\n".join(preview.commands)), ("Modeled diff", preview.diff), ("Current configuration", preview.device.running)):
            editor = QPlainTextEdit(text)
            editor.setReadOnly(True)
            editor.setFont(QFont("Consolas", 10))
            tabs.addTab(editor, title)
        layout.addWidget(tabs)
        layout.addWidget(button("Copy commands", lambda: QApplication.clipboard().setText("\n".join(preview.commands))))
        approve = QCheckBox("I reviewed the target, selected interfaces, and commands.")
        layout.addWidget(approve)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        apply = buttons.addButton("Apply and verify", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setEnabled(False)
        approve.toggled.connect(apply.setEnabled)
        apply.clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.run_device("Applying commands and verifying resulting state…", lambda: self.service.apply(preview), self.applied)

    def applied(self, result):
        device, path, warnings = result
        self.changes = ChangeSet()
        self.discovered(device)
        self.update_history()
        self.status.setText(f"Configuration verified. {'Warning: ' + ', '.join(warnings) if warnings else ''}{'Not saved to startup yet. ' if self.service.driver.save_command else ''}Backups: {path}")

    def save_startup(self):
        device, command = self.device, self.service.driver.save_command
        if QMessageBox.question(self, "Save to startup", f"Send this command to {device.hostname}?\n\n{command}\n\nEverything now running replaces the startup configuration, including changes made outside this app. Staged changes that are not applied yet are not included.") != QMessageBox.StandardButton.Yes: return
        def saved(path):
            self.update_history(); self.connection_activity.end(self.ready_text)
            self.status.setText(f"Saved to startup on {device.hostname}. The configuration will survive a reboot.")
        self.run("Saving to startup configuration…", lambda: self.service.save_startup(device), saved)

    def raw_command(self):
        if self.busy or not self.service: return
        command = self.raw.text().strip()
        if not command: return
        if not read_only(command):
            QMessageBox.information(self, "Managed console", "This activity panel supports read-only commands such as show and display. Use the reviewed deployment workflow for changes, or open Raw console for a manual session.")
            return
        # Block shell escapes, control characters, and pipe extensions in this read-only console.
        if any(ord(c) < 32 or ord(c) > 126 for c in command) or any(c in command for c in "|;?"):
            QMessageBox.warning(self, "Unsupported terminal input", "Enter one read-only command without pipes or control characters.")
            return
        self.raw.clear()
        self.run("Reading console response…", lambda: self.service.execute(command), lambda _: self.status.setText("Console command completed."))

    def update_history(self):
        self.history.setPlainText(f"Local data: {self.store.root}\nBackups contain device configuration, which may include secrets. Protect this folder.\n\n" + "\n\n".join(f"{date}  •  {host}  •  {status}\n{path}" for date, host, status, path in self.store.history()))

    def closeEvent(self, event):
        self.poll_timer.stop(); self.link_timer.stop()
        if self.busy and self.attempt:
            self.closing = True; self.cancel_attempt(); event.ignore()
            return
        if self.busy and self.reading and hasattr(self.service.transport, "cancel"):
            self.closing = True; self.service.transport.cancel(); event.ignore()
            return
        self.stop_probe()
        if self.busy or self.provisioning.busy or self.firewall_api.busy:
            QMessageBox.information(self, "Operation in progress", "Wait for the active console operation to finish before closing.")
            event.ignore()
        else:
            if self.service: self.service.transport.close()
            self.closing = True
            for thread in (self.polling, self.link_check):
                if thread: thread.wait(5000)
            self.provisioning.shutdown()
            if self.firewall_api.service:
                try: self.firewall_api.service.close()
                except Exception as error:
                    QMessageBox.warning(self, "Remote session cleanup", "Remote logout could not be confirmed. Inspect any pending API session on the device.\n" + str(error))
            event.accept()


def label(text, name):
    widget = QLabel(text)
    widget.setObjectName(name)
    return widget


def main():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Floyd1551.NetworkProvisioningStudio")
    if "--smoke-test" in sys.argv:
        from .release_smoke import run
        index = sys.argv.index("--smoke-test")
        sys.exit(run(Path(sys.argv[index + 1])))
    app = QApplication(sys.argv)
    app.setApplicationName("Network Provisioning Studio")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    data = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "share"))) / "VisualSwitchConfigurator"
    problems = load_libraries(data / "libraries")
    window = Window(Store(data), auto_connect=True)
    window.show()
    if problems: QMessageBox.warning(window, "Command library not loaded", "These files in the libraries folder were skipped:\n\n" + "\n".join(problems))
    sys.exit(app.exec())


if __name__ == "__main__": main()

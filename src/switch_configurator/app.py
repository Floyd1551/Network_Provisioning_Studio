import os
import re
from html import escape
import sys
import time
from itertools import groupby
from types import SimpleNamespace
from pathlib import Path
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QLineEdit, QPlainTextEdit, QTabWidget, QTextBrowser, QStackedWidget,
    QListWidget, QListWidgetItem, QAbstractItemView, QDialog, QDialogButtonBox,
    QFormLayout, QCheckBox, QMenu, QMessageBox, QInputDialog, QScrollArea)
from .bundles import member_of, next_number, summary, touched
from .model import ChangeSet, PROFILES, natural_key, offered
from .transport import DemoTransport, SerialTransport
from .service import Service
from .provisioning.console import RouterSession
from .storage import Store
from .survey import guess
from .vendors.library import Equipment, read_only
from .vendors import DRIVERS, EQUIPMENT, get_driver, load_libraries
from . import __version__
from .report import LOG, compose
from .activity import Activity, PortScan, Task
from .autoconnect import AutoConnect
from .login_ui import LoginBroker
from .logins import LoginBook
from .chrome import HistoryPage, Rail, StartPage, STATES, port_html, rows_html
from .binder import record
from .binder_ui import keep_current
from .bundle_ui import BundleEditor
from .cycle import ChangeStrip
from .dialogs import ReportDialog, ReviewDialog, SetupDialog
from .health import check
from .health_ui import HealthDialog
from .first_setup import Answers, looks_new, supported
from .replace import connected_serials, sources
from .risks import risks
from .undo import possible, reverse
from .panel import FACE, JACK, NAME, PortPanel
from .theme import CABLE, ERROR, LINK, MUTED, PLAIN, STYLE, TRUNK, cable_colors, fit
from .panel_layout import layout as panel_layout, short

def led(color): return f"<span style='color:{color}'>■</span>&nbsp;"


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
        except Exception as error: LOG.exception("Operation failed"); self.failure.emit(str(error))
        finally: self.service.log = previous


class PortEditor(QDialog):
    def __init__(self, names, device, store, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Configure selected ports")
        fit(self, 580, 700)
        self.store = store
        self.device, self.capabilities = device, device.capabilities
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
        choices |= {key: list(values) for key, values in device.choices.items()}
        labels = {"description": "Description", "enabled": "Administrative state", "mode": "Switchport mode",
                  "access_vlan": "Access VLAN", "voice_vlan": "Voice VLAN (0 = remove)", "native_vlan": "Native VLAN",
                  "allowed_vlans": "Allowed VLANs", "poe": "PoE", "speed": "Speed (Mbps)", "duplex": "Duplex",
                  "portfast": "PortFast", "bpduguard": "BPDU Guard"}
        first = device.ports[names[0]].config
        for key, label in labels.items():
            check = QCheckBox(label)
            editor = QComboBox() if key in choices else QLineEdit()
            if key in choices: editor.addItems(choices[key])
            if key in device.choices and first[key] and first[key] not in choices[key]: editor.addItem(first[key])  # set by hand on the switch; shown as it is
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
                check.setToolTip("Not implemented for this platform; no substitute command will be sent."
                                 + (" For a phone with a computer behind it, use trunk mode: the computer's VLAN as native, and the phone's VLAN allowed." if key == "voice_vlan" else ""))
            form.addRow(check, editor)
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        layout.addWidget(button("Save checked fields as custom profile…", self.save_profile))
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#ff7a59")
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
        usable = {key: offered(self.device, key, value) for key, value in patch.items() if key in self.capabilities}
        usable = {key: value for key, value in usable.items() if value is not None}
        for key, (check, editor) in self.fields.items():
            check.setChecked(key in usable)
            if key in usable: self.set_value(key, usable[key])
        skipped = sorted(set(patch) - set(usable))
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


def own_macs():
    """This computer's hardware addresses, to notice the port it is plugged into."""
    from PySide6.QtNetwork import QNetworkInterface
    return [card.hardwareAddress() for card in QNetworkInterface.allInterfaces() if card.hardwareAddress()]


def button(text, action, primary=False):
    widget = QPushButton(text)
    widget.clicked.connect(action)
    if primary: widget.setObjectName("primary")
    return widget


class Window(QMainWindow):
    device_read = Signal(object, object)
    crashed = Signal()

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
        self.link_check = self.successor = None  # successor: (serial numbers or model, First-time setup answers) after replacing a switch
        self.reading = False
        self.standing = ("", "")
        self.ready_text = ""
        self.device_read.connect(self.first_view)
        self.last_activity, self.unusable = 0, []
        self.closing = False
        self.setWindowTitle(f"Network Provisioning Studio • {__version__}")
        self.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "app.ico")))
        self.resize(1440, 990)
        self.setMinimumSize(1100, 740)
        root = QWidget()
        self.setCentralWidget(root)
        frame = QHBoxLayout(root); frame.setContentsMargins(0, 0, 0, 0); frame.setSpacing(0)
        self.tabs = QTabWidget(); self.tabs.setObjectName("pages"); self.tabs.tabBar().hide()
        self.rail = Rail(self.tabs, "v" + __version__); frame.addWidget(self.rail)
        layout = QVBoxLayout(); layout.setContentsMargins(22, 18, 22, 12); frame.addLayout(layout, 1)
        self.switch_header = QWidget()
        header = QVBoxLayout(self.switch_header); header.setContentsMargins(9, 0, 9, 0)
        top = QHBoxLayout(); header.addLayout(top)
        identity = QVBoxLayout(); identity.setSpacing(2); top.addLayout(identity, 1)
        self.metrics, self.facts = label("", "brand"), label("", "muted")
        for widget in (self.metrics, self.facts): widget.setTextFormat(Qt.TextFormat.PlainText); identity.addWidget(widget)
        self.session = QLabel(); self.session.setTextFormat(Qt.TextFormat.RichText); top.addWidget(self.session)
        self.cancel_button = button("Cancel", self.cancel_attempt)
        self.refresh_button = button("Refresh", self.refresh)
        self.disconnect_button = button("Disconnect", self.disconnect_device)
        self.manual_button = button("Connection settings", lambda: self.show_manual(self.manual_button.isChecked())); self.manual_button.setCheckable(True)
        for widget in (self.cancel_button, self.refresh_button, self.disconnect_button, self.manual_button): top.addWidget(widget)
        self.source = QComboBox()
        self.source.setMinimumContentsLength(24)
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        if allow_simulation: self.source.addItem("Simulated switch • test fixture", None)
        else: self.source.addItem("Select a COM port", None)
        self.baud = QComboBox()
        self.baud.addItems(["Auto", "9600", "19200", "38400", "57600", "115200"])
        self.platform = QComboBox()
        self.platform.addItem("Detect automatically", "auto")
        for ident, cls in DRIVERS.items(): self.platform.addItem(cls.label, ident)
        for ident, cls in EQUIPMENT.items(): self.platform.addItem(cls.label, ident)
        self.scan_button = button("Rescan", self.scan_ports)
        self.connect_button = button("Connect", self.connect_device, True)
        self.terminal_button = button("Raw console…", self.open_terminal)
        self.auto_check = QCheckBox("Connect automatically")
        self.auto_check.setToolTip("Try USB console cables as they are plugged in. Connecting only reads from the device.")
        self.auto_check.setChecked(auto_connect and store.setting("auto_connect", True))
        self.auto_check.toggled.connect(self.auto_toggled)
        self.ignore_button = button("Ignore port", self.toggle_ignore)
        self.ignore_button.setToolTip("Never open this adapter automatically. You can still connect to it yourself.")
        self.manual = QWidget(); settings = QVBoxLayout(self.manual); settings.setContentsMargins(0, 6, 0, 4)
        first, second = QHBoxLayout(), QHBoxLayout(); settings.addLayout(first); settings.addLayout(second)
        for widget in (QLabel("Port"), self.source, QLabel("Speed"), self.baud, QLabel("Device type"), self.platform, self.connect_button): first.addWidget(widget)
        first.addStretch()
        for widget in (self.auto_check, self.ignore_button, self.scan_button, self.terminal_button): second.addWidget(widget)
        second.addStretch()
        header.addWidget(self.manual)
        self.connection_activity = Activity(); self.connection_activity.text.setObjectName("muted")
        header.addWidget(self.connection_activity)
        layout.addWidget(self.switch_header)
        layout.addWidget(self.tabs, 1)
        workspace = QWidget()
        work = QVBoxLayout(workspace); work.setSpacing(10)
        toolbar = QHBoxLayout()
        self.view = QComboBox()
        self.view.addItems(["Front panel", "Group by VLAN", "Group by link state"])
        self.view.currentIndexChanged.connect(self.render_ports)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a port, description, VLAN, neighbor or MAC address")
        self.search.textChanged.connect(lambda text: (self.render_ports(), text and self.ports.reveal_match()))
        toolbar.addWidget(self.view)
        toolbar.addWidget(self.search, 1)
        self.wizard_button = button("Provisioning wizard…", self.open_switch_wizard)
        self.vlan_button = button("Create or rename VLAN…", self.create_vlan)
        self.setup_button = button("First-time setup…", self.first_setup)
        self.setup_button.setToolTip("Give a new or erased switch its name, address and login")
        self.tools_button = QPushButton("Tools"); tools = QMenu(self.tools_button); self.tools_button.setMenu(tools); tools.setToolTipsVisible(True)
        def tool(title, action, tip): entry = tools.addAction(title); entry.triggered.connect(lambda _=False: action()); entry.setToolTip(tip); return entry
        self.health_action = tool("Health check…", self.check_health, "Look for risky or wasteful settings, and stage the fixes you want")
        self.test_action = tool("Find and test…", self.find_and_test, "Find a port or a device, and test ports, cables and SFP modules")
        self.replace_action = tool("Replace a switch…", self.replace_switch, "Give this switch the ports, VLANs and bundles of another one")
        for widget in (self.tools_button, self.vlan_button, self.setup_button, self.wizard_button): toolbar.addWidget(widget)
        work.addLayout(toolbar)
        self.ports = PortPanel()
        self.ports.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ports.customContextMenuRequested.connect(self.port_menu)
        self.ports.itemSelectionChanged.connect(self.selection_changed)
        self.ports.itemDoubleClicked.connect(lambda _: self.configure())
        work.addWidget(self.ports, 5)
        self.legend = QLabel(); self.legend.setTextFormat(Qt.TextFormat.RichText); self.legend.setWordWrap(True); work.addWidget(self.legend)
        self.chassis = label("", "muted"); self.chassis.setWordWrap(True); work.addWidget(self.chassis)
        inspector = QHBoxLayout(); work.addLayout(inspector, 2)
        self.details = QTextBrowser(); self.details.setObjectName("details"); self.details.setOpenLinks(False)
        inspector.addWidget(self.details, 1)
        self.configure_button = button("Configure port…", self.configure, True)
        self.bundle_button = button("Bundle ports…", self.edit_bundle)
        actions = QVBoxLayout(); actions.addWidget(self.configure_button); actions.addWidget(self.bundle_button); self.test_button = button("Test port…", self.find_and_test); actions.addWidget(self.test_button); actions.addStretch(); inspector.addLayout(actions)
        self.clear_button = button("Discard changes", self.clear_changes)
        self.preview_button = button("Review and apply…", self.preview_changes, True)
        self.undo_button = button("Undo last change…", lambda: self.undo_change(self.standing[1]))
        self.startup_button = button("Write to memory…", self.save_startup)
        self.strip = ChangeStrip((self.preview_button, self.clear_button), (self.undo_button,), (self.startup_button,))
        self.pending = self.strip.notes[0]; self.pending.setText("No changes waiting")
        work.addWidget(self.strip)
        from .equipment_ui import EquipmentView
        self.equipment = EquipmentView()
        self.equipment.requested.connect(self.equipment_action)
        self.equipment.wanted.connect(self.equipment_details)
        self.workspaces = QStackedWidget(); self.workspaces.addWidget(workspace); self.workspaces.addWidget(self.equipment)
        self.start_page = StartPage(); self.workspaces.addWidget(self.start_page)
        self.start_page.choose.clicked.connect(lambda: self.show_manual(True))
        self.start_page.manager.clicked.connect(lambda: os.startfile("devmgmt.msc"))
        self.start_page.rescue.clicked.connect(self.rescue_switch)
        self.start_page.saved.clicked.connect(lambda: self.tabs.setCurrentWidget(self.saved_devices))
        self.rail.add(self.workspaces, "Device", "device", "The connected device and its ports")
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
        self.rail.add(console, "Console", "console", "Everything sent to and received from the device")
        self.inventory = QPlainTextEdit()
        self.inventory.setReadOnly(True)
        self.inventory.setPlaceholderText("Connect a device to see what it reported.")
        self.rail.add(self.inventory, "Output", "output", "What the device reported when it was read")
        self.history = HistoryPage()
        self.history.undo_wanted.connect(self.undo_change)
        self.rail.add(self.history, "History", "history", "Changes sent, and their backups")
        from .topology_ui import TopologyPage
        self.topology = TopologyPage(store)
        self.topology.vlans_wanted.connect(self.stage_vlans)
        self.rail.add(self.topology, "Plan", "plan", "A diagram of your network, found or planned")
        self.rail.report.clicked.connect(self.report_problem)
        self.crashed.connect(lambda: self.connection_activity.text.setText("Something went wrong inside the app. If it keeps happening, choose Report a problem in the side menu."))
        from .provisioning.ui import ProvisioningPane
        self.provisioning = ProvisioningPane(store, self, allow_simulation=allow_simulation)
        self.rail.add(self.provisioning, "Routers", "router", "Routers and firewalls over a console cable or SSH")
        from .firewall_api.ui import APIPane
        self.firewall_api = APIPane(store, self, allow_simulation=allow_simulation)
        self.rail.add(self.firewall_api, "Firewalls", "firewall", "Firewalls over their web APIs")
        self.firewall_api.history_changed.connect(self.update_history)
        from .inventory_ui import InventoryPane
        self.saved_devices = InventoryPane(store, self)
        self.saved_devices.connect_requested.connect(self.load_saved_connection)
        self.saved_devices.capture_requested.connect(self.capture_lab_evidence)
        self.saved_devices.save_requested.connect(self.save_connected_device)
        for source in (self.connection_activity, self.provisioning.operation_activity): self.saved_devices.progress.follow(source)
        self.rail.add(self.saved_devices, "Saved", "saved", "Saved devices and logins")
        self.tabs.currentChanged.connect(self.show_header)
        self.provisioning.controls_changed.connect(self.update_controls)
        self.provisioning.history_changed.connect(self.update_history)
        self.provisioning.history_changed.connect(lambda: setattr(self, "last_activity", time.monotonic()))
        self.status = label("Ready. Select the connection settings for your device.", "muted")
        layout.addWidget(self.status)
        self.set_session("Not connected"); self.identify("No device connected")
        self.show_manual(not self.auto_check.isChecked())
        root.setFocusPolicy(Qt.FocusPolicy.ClickFocus); root.setFocus()  # no button starts out highlighted
        self.update_history()
        self.render_ports()
        self.update_controls()
        self.source.currentIndexChanged.connect(self.update_controls)
        if not allow_simulation: self.scan_ports()
        self.poll_timer = QTimer(self); self.poll_timer.setInterval(2000); self.poll_timer.timeout.connect(self.poll_ports)
        self.link_timer = QTimer(self); self.link_timer.setInterval(10000); self.link_timer.timeout.connect(self.check_link)
        if auto_connect: self.poll_timer.start(); self.link_timer.start()

    def set_session(self, text, live=False, note=""):
        self.session.setText(f"<div align='right'>{led(LINK if live else MUTED)}{escape(text)}" + (f"<br><span style='color:{MUTED}'>{escape(note)}</span>" if note else "") + "</div>")

    def live_session(self):
        """Say how the device is reached."""
        transport = self.service.transport
        if transport.simulated: self.set_session("Simulated device", True)
        elif self.live_port: self.set_session(f"Connected on {self.live_port}", True, f"{transport.baud} baud")
        else: self.set_session("Connected over SSH", True)

    def identify(self, name, *facts):
        self.metrics.setText(name); self.facts.setText("   ".join(filter(None, facts))); self.facts.setVisible(any(facts))

    def show_manual(self, shown):
        self.manual.setVisible(shown); self.manual_button.setChecked(shown)

    def show_start(self):
        """Tell the user what to do next while no device is open."""
        ready = [port for port in self.auto.ports.values() if port.eligible and port.key not in self.auto.ignored]
        if self.provisioning.on_console: self.start_page.say("This device is open under Routers", "Choose Routers in the side menu to see its interfaces.", True)
        elif self.busy and self.attempt: self.start_page.say(f"Connecting to {self.attempt.port}", "Reading the brand, model and ports. Nothing is changed on the device.", True)
        elif self.service: self.start_page.say("The device could not be read", "Refresh to try again, or reconnect using the settings above.")
        elif not self.auto_check.isChecked(): self.start_page.say("Connect to a device", "Automatic connection is off. Choose a port above, then Connect.")
        elif ready and all(port.device in self.auto.held for port in ready): self.start_page.say("Ready to connect", "The cable is still plugged in. Choose Connect above to open the device again.")
        elif ready: self.start_page.say("Looking for a device", "The cable is plugged in. If nothing answers, check that the device is on and the other end is in its console port.")
        elif self.unusable: self.start_page.say(self.unusable[0].title, self.unusable[0].advice, driver=True)
        else: self.start_page.say("Plug in a console cable", "The speed, brand and model are found for you. Connecting only reads from the device.")

    def show_header(self, _=None):
        """The connection bar belongs to the switch pages, and to a router reached over the console."""
        current = self.tabs.currentWidget()
        shown = current not in (self.provisioning, self.firewall_api, self.saved_devices, self.topology)
        self.switch_header.setVisible(shown or current is self.provisioning and self.provisioning.on_console)
        self.status.setVisible(shown)

    def leave_router(self, reason="The console session ended."):
        if self.provisioning.on_console: self.provisioning.release(reason); self.show_header()

    def poll_ports(self):
        if self.polling or self.closing: return
        scan = self.polling = PortScan()
        scan.unusable.connect(self.cables_seen); scan.found.connect(self.ports_seen)
        def finished(): self.polling = None; scan.deleteLater()
        scan.finished.connect(finished)
        scan.start()

    def cables_seen(self, cables):
        if cables == self.unusable or self.closing: return
        self.unusable = cables; self.show_start()

    def ports_seen(self, ports):
        """React to plugged and unplugged cables. Changes seen mid-operation are handled once it ends."""
        present = {port.device for port in ports}
        for active in (self.attempt, self.probe):
            if active and active.port not in present: active.transport.cancel()
        if self.busy or self.closing or QApplication.activeModalWidget() or self.provisioning.on_console and self.provisioning.busy: return
        added, removed = self.auto.update(ports)
        if added or removed: QTimer.singleShot(0, self.show_start)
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
        if not self.auto_check.isChecked() or self.busy or self.probe or self.closing or self.device or self.provisioning.on_console or self.changes: return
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
        self.set_session("Connecting", note=port); self.identify("Connecting…"); self.show_manual(False)
        self.run_device(f"Connecting to {port}…", self.service.connect, self.discovered)

    def cancel_attempt(self):
        if self.attempt: self.connect_button.setEnabled(False); self.attempt.transport.cancel()

    def disconnected(self, reason):
        """End the session, keeping staged changes for the same device."""
        port, self.live_port = self.live_port, None
        if self.service: self.service.transport.close()
        if self.identity and self.changes: self.parked = (self.identity, self.changes)
        self.leave_router(reason)
        self.service = self.device = self.identity = None
        self.changes, self.standing = ChangeSet(), ("", "")
        if port: self.auto.release(port)
        self.set_session("Not connected"); self.identify("No device connected")
        if not self.auto_check.isChecked(): self.show_manual(True)
        self.inventory.clear()
        self.render_ports()
        self.pending.setText("No changes waiting")
        kept = " Staged changes are kept until it returns." if self.parked else ""
        self.connection_activity.end(reason + kept); self.status.setText(reason + kept)
        self.update_controls()

    def disconnect_device(self):
        if self.busy or not self.service: return
        port = self.live_port
        self.disconnected("Disconnected. Click Connect to return.")
        if port: self.auto.hold(port)
        self.show_manual(True); self.show_start()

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
        if not on: self.stop_probe(); self.show_manual(True)
        self.show_start()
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

    def show_unknown(self, port, baud, message, looks_like):
        if self.closing: return
        if self.busy: QTimer.singleShot(50, lambda: self.show_unknown(port, baud, message, looks_like)); return
        from .unknown_ui import UnknownDialog
        self.broker.reset()
        if UnknownDialog(message, looks_like, self.new_transport(port, baud), self).exec() == UnknownDialog.TERMINAL: self.show_terminal(port, baud, message)
        else: self.connection_activity.end("This device is not supported yet. Raw console works with it.")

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
            message = self.unusable[0].title + "." if self.unusable and not ports else (f"Found {len(ports)} COM port(s). Select a port, then connect." if ports else "No COM ports detected. Check the console cable and USB serial driver in Windows Device Manager, then Rescan.")
            self.connection_activity.end(message)
        def failed(message):
            self.fill_sources([]); self.source.setItemText(0, "Port scan failed")
            self.connection_activity.end("Port scan failed: " + message + ". Check Windows Device Manager and retry Rescan.")
        scan.unusable.connect(self.cables_seen); scan.found.connect(found); scan.failed.connect(failed)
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
        if isinstance(device, Equipment): self.connection_activity.end(self.ready_text); self.topology.see(device); self.document(device); return
        if found.lost:
            port = self.live_port
            self.disconnected("The device stopped answering while its neighbors were being read.")
            if port: self.auto.hold(port)
            self.show_manual(True); self.show_start()
            return
        found.add_to(device)
        self.show_device(device)
        self.topology.see(device)
        self.document(device)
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
        self.set_session("Not connected"); self.identify("No device connected"); self.show_manual(True); self.render_ports()
        if transport.hostname:
            problem = self.broker.connected(transport.hostname)
            if problem: message += " " + problem
        self.auto.hold(attempt.port)
        if transport.stopped.is_set() or message.startswith("Login cancelled"):
            self.connection_activity.end("Connection cancelled. Click Connect to try again."); self.status.setText("Connection cancelled.")
            return True
        unknown = transport.hostname and service.driver is None and not service.routed
        if transport.console_required or unknown:
            if unknown: message = f"{transport.hostname} answered, but its system is not supported for visual editing yet."
            self.transcript.appendPlainText(message)
            self.connection_activity.end(message); self.status.setText(message)
            if unknown or transport.surveyable: QTimer.singleShot(0, lambda: self.show_unknown(attempt.port, transport.baud, message, guess(service.seen)))
            else: QTimer.singleShot(0, lambda: self.show_terminal(attempt.port, transport.baud, message))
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
        self.identify("Device state unavailable", "Reconnect or refresh"); self.show_manual(True)
        self.update_history()
        QMessageBox.critical(self, "Operation failed", message)

    def update_controls(self):
        router = self.provisioning.on_console
        self.show_start()
        available = self.device is not None and not self.busy
        for widget in (self.source, self.baud, self.platform, self.scan_button, self.connect_button, self.terminal_button): widget.setEnabled(not self.busy)
        valid_source = self.source.currentData() is not None or self.allow_simulation
        cancellable = self.busy and self.attempt is not None and not self.attempt.transport.stopped.is_set()
        self.cancel_button.setVisible(bool(self.busy and self.attempt)); self.cancel_button.setEnabled(cancellable)
        for widget in (self.refresh_button, self.disconnect_button): widget.setVisible(self.service is not None and self.attempt is None)
        self.connect_button.setText("Cancel" if self.busy and self.attempt else "Connect")
        self.connect_button.setEnabled(cancellable or (not self.busy and valid_source))
        self.disconnect_button.setEnabled(self.service is not None and not self.busy)
        port = self.auto.ports.get(self.source.currentData()) if isinstance(self.source.currentData(), str) else None
        self.ignore_button.setEnabled(port is not None and not self.busy)
        self.ignore_button.setText("Stop ignoring" if port and port.key in self.auto.ignored else "Ignore port")
        self.terminal_button.setEnabled(not self.busy and self.source.currentData() is not None)
        self.refresh_button.setEnabled(self.service is not None and not self.busy)
        self.equipment.setEnabled(available)
        for widget in (self.tools_button, self.vlan_button, self.wizard_button): widget.setEnabled(available)
        for widget in (self.ports, self.view, self.search): widget.setEnabled(available or (self.device is not None and self.reading))
        self.configure_button.setEnabled(available and bool(self.ports.selectedItems()))
        self.preview_button.setEnabled(available and bool(self.changes))
        chosen = self.selected_ports() if self.device and not isinstance(self.device, Equipment) else []
        held = {b.number: b for n in chosen if (b := member_of(self.device, n))}
        self.bundle_button.setVisible(bool(chosen) and self.device.bundle_edits)
        self.bundle_button.setText("Edit bundle…" if held else "Bundle ports…")
        self.bundle_button.setEnabled(available and (len(held) == 1 or not held and len(chosen) > 1))
        self.bundle_button.setToolTip("Change what this bundle carries, add or remove ports, or take it apart." if held else "Use several cables to the same device as one faster link that keeps working if one cable fails. Select two or more ports.")
        self.test_button.setVisible(bool(chosen)); self.test_button.setEnabled(available)
        self.setup_button.setVisible(self.device is not None and supported(self.device) and self.live_or_simulated())
        self.setup_button.setEnabled(available and not self.changes)
        self.undo_button.setEnabled(available and self.standing[0] == "trial" and not self.changes and not possible(self.standing[1]))
        self.saved_devices.allow(bool(self.sessions()) and not self.busy and not self.provisioning.busy)
        self.topology.can_stage(available and not isinstance(self.device, Equipment))
        savable = self.service is None or self.service.driver is None or bool(self.service.driver.save_command)
        self.strip.show_state(self.pending.text(), self.standing[0] == "trial", self.standing[0] == "kept", savable, self.device is not None)
        self.startup_button.setEnabled(available and self.service is not None and self.service.driver is not None and bool(self.service.driver.save_command))
        self.clear_button.setEnabled(not self.busy and bool(self.changes))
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
        if self.changes:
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
        self.render_ports()
        self.set_session("Raw console open", note=port); self.identify("Raw console")
        self.update_controls()
        from .terminal import TerminalDialog
        key = self.auto.ports[port].key if port in self.auto.ports else port
        TerminalDialog(port, self.selected_baud() or self.store.setting("bauds", {}).get(key, 9600), self).exec()
        self.set_session("Not connected"); self.identify("Raw console closed", "Connect to read the device again"); self.show_manual(True)
        self.pending.setText("No changes waiting")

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
        self.live_session(); self.show_manual(False)
        self.identify(session.hostname, session.snapshot.model, session.service.driver.label)
        self.ready_text = "Ready — " + session.hostname + "." + note
        self.connection_activity.end(self.ready_text)
        self.provisioning.adopt(session.service, session.snapshot)
        self.topology.see(session.snapshot)
        self.document(session.snapshot)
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
        self.live_session(); self.show_manual(False)
        if isinstance(device, Equipment):
            self.ready_text = "Ready — " + device.hostname + "." + note
            self.connection_activity.end(self.ready_text)
            self.identify(device.hostname, device.model, device.version and "Version " + device.version, *(f"{title}: {len(rows)}" for title, rows in device.tables.items()))
            self.status.setText("State refreshed. " + "; ".join(device.warnings))
            self.show_device(device)
            return
        self.standing = self.service.standing(device)
        up = sum(port.status == "connected" for port in device.ports.values())
        self.identify(device.hostname, device.model, "Version " + device.version, f"{up} of {len(device.ports)} ports linked", f"{len(device.vlans)} VLANs")
        self.status.setText("State refreshed. " + ("; ".join(device.warnings) if device.warnings else "This looks like a new switch. Choose First-time setup to give it a name, an address and a login." if looks_new(device) and self.live_or_simulated() else "Your last change is running but not written to memory yet." if self.standing[0] == "trial" else "Select ports to begin."))
        self.show_device(device)

    def show_device(self, device):
        if isinstance(device, Equipment):
            self.inventory.setPlainText(device.running)
            self.render_ports()
            return
        known = {(n.name, n.port) for port in device.ports.values() for n in port.neighbors}
        macs = {a.mac for port in device.ports.values() for a in port.addresses or ()}
        read = any(port.addresses is not None or port.neighbors for port in device.ports.values())
        self.chassis.setText((f"{len(known)} neighbor{'s' * (len(known) != 1)} and {len(macs)} learned address{'es' * (len(macs) != 1)} found. " if read else "") + "Port positions are worked out from their names, so a socket with two names appears twice.")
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
        elif profile.platform in DRIVERS or profile.transport == "Serial" and (profile.platform in EQUIPMENT or profile.platform in ROUTER_DRIVERS):
            self.platform.setCurrentIndex(max(0, self.platform.findData(profile.platform)))  # a router on a console cable is recognized while connecting
            if profile.transport == "Serial":
                index = self.source.findData(profile.host)
                if index < 0: self.source.addItem(profile.name + " — " + profile.host, profile.host); index = self.source.count() - 1
            else:
                self.source.addItem(profile.name + " — SSH " + profile.host, profile); index = self.source.count() - 1
            self.source.setCurrentIndex(index); self.tabs.setCurrentIndex(0)
        else: QMessageBox.warning(self, "Unsupported connection", "This platform/connection combination is not supported.")

    def sessions(self):
        """What is connected now: (title, service, snapshot, what shows a new reading, whether it is a router or firewall)."""
        found = []
        if self.device and self.service: found.append(("Connected device: " + self.device.hostname, self.service, self.device, self.discovered, False))
        if self.provisioning.snapshot and self.provisioning.service:
            found.append(("Router / firewall: " + self.provisioning.snapshot.hostname, self.provisioning.service, self.provisioning.snapshot, self.provisioning.discovered, True))
        return found

    def choose_session(self, title, question):
        if self.busy or self.provisioning.busy or self.firewall_api.busy: return None
        found = self.sessions()
        if not found: QMessageBox.information(self, title, "Connect to a device first."); return None
        if len(found) == 1: return found[0]
        choice, ok = QInputDialog.getItem(self, title, question, [session[0] for session in found], 0, False)
        return next(session for session in found if session[0] == choice) if ok else None

    @staticmethod
    def session_profile(service, snapshot, router):
        """A saved device filled in from a session. It never holds a password."""
        from .inventory import DeviceProfile
        transport, options = service.transport, getattr(service.transport, "options", None)
        profile = DeviceProfile(snapshot.hostname, service.driver.id if router else snapshot.driver_id, "", model=snapshot.model, firmware=getattr(snapshot, "version", ""))
        if options: profile.host, profile.port, profile.username, profile.trust_file = options["host"], options["port"], options["username"], options.get("alt_key_file", "")
        else: profile.host, profile.transport = getattr(transport, "port", ""), "Serial"
        return profile

    def save_connected_device(self):
        session = self.choose_session("Save connected device", "Which connected device?")
        if not session: return
        _, service, snapshot, _, router = session
        if service.transport.simulated:
            QMessageBox.information(self, "Save connected device", "This is a simulated device, so there is no connection to save."); return
        result = self.saved_devices.save_connected(self.session_profile(service, snapshot, router))
        if result and result[1]: self.capture_session(session, result[0].id)

    def capture_lab_evidence(self):
        session = self.choose_session("Lab evidence", "Refresh and capture which connected session?")
        if not session: return
        _, service, snapshot, _, router = session
        known = None if service.transport.simulated else self.saved_devices.inventory.known(self.session_profile(service, snapshot, router))
        self.capture_session(session, known.id if known else "")

    def capture_session(self, session, ident=""):
        """Read the device again and keep everything it said. ident is the saved device it belongs to."""
        _, service, _, discovered, router = session
        from .qualification import capture
        def operation():
            snapshot = service.discover() if router else service.discover_all()
            return snapshot, capture(self.store, snapshot, service.transport.simulated)
        def finished(result):
            snapshot, path = result
            if ident: self.saved_devices.inventory.captured(ident, path); self.saved_devices.refresh()
            discovered(snapshot)
            QMessageBox.information(self, "Capture saved", "What the device reported was saved to:\n" + str(path) + "\n\nIt holds the full configuration, which can include passwords, so check it before sharing. It records what was read. It does not prove that changes work on this model.")
        if router: self.provisioning.run(operation, finished)
        else: self.run("Capturing the device…", operation, finished)

    def render_ports(self):
        selected = {item.data(Qt.ItemDataRole.UserRole) for item in self.ports.selectedItems()}
        self.ports.clear()
        other = isinstance(self.device, Equipment)
        self.workspaces.setCurrentIndex(1 if other else 0 if self.device else 2)
        if other: self.equipment.show_device(self.device); self.update_controls(); return
        self.equipment.clear()
        if not self.device: return
        view = self.view.currentIndex()
        values = list(self.device.ports.values())
        colors = cable_colors(set(self.device.vlans) | {int(port.vlan) for port in values if port.vlan.isdigit()})
        members = panel_layout([port.name for port in values], self.device.driver_id)
        cells = {cell.name: (cell, group) for member in members for group in member.groups for cell in group.cells}
        group_name = (lambda port: "Trunks" if port.vlan == "trunk" else f"VLAN {port.vlan}") if view == 1 else (lambda port: port.status.capitalize())
        if view: values = [port for port in values if self.port_matches(port)]
        if view: values.sort(key=lambda port: (natural_key(group_name(port)), natural_key(port.name)))
        bundling = set(touched(self.device, self.changes))
        for port in values:
            pending = " *" if port.name in self.changes.ports or port.name in bundling else ""
            mode = "TRUNK" if port.vlan == "trunk" else f"VLAN {port.vlan}"
            detail = port.config["description"] or ", ".join(n.name for n in port.neighbors)
            item = QListWidgetItem(f"{short(port.name)}{pending}\n● {port.status}\n{mode}\n{detail[:19]}")
            item.setData(NAME, port.name)
            cell, group = cells[port.name]
            vlan = {"trunk": "T", "routed": "R"}.get(port.vlan, port.vlan if port.vlan.isdigit() else "")
            color = colors[int(port.vlan)] if port.vlan.isdigit() else TRUNK if port.vlan == "trunk" else PLAIN
            up, blocked = port.status == "connected", port.status == "err-disabled"
            item.setData(JACK, dict(label=cell.label, vlan=vlan, status=port.status, uplink=group.uplink, bottom=cell.row == 1,
                                    pending=bool(pending), neighbor=bool(port.neighbors), color=color))
            item.setData(FACE, dict(title=short(port.name) + pending, lines=[STATES.get(port.status, port.status), detail or mode.capitalize().replace("Vlan", "VLAN")], led=LINK if up else ERROR if blocked else MUTED,
                                    plug=color if up else ERROR if blocked else None, mark="!" if blocked else "×" if port.status == "disabled" else vlan, pending=bool(pending)))
            learned = f"\n{len({a.mac for a in port.addresses})} learned addresses" if port.addresses else ""
            item.setToolTip(f"{port.name}{' • ' + port.config['description'] if port.config['description'] else ''}\n{port.status} • {mode} • {port.speed} • PoE {port.poe} / {port.watts} W\nNeighbor: {port.neighbor}{learned}"
                            + ("\nStaged changes" if pending else "") + (f"\nPart of {bundle.name}" if (bundle := member_of(self.device, port.name)) else "\nRead-only: routed, bundled, or template port" if not port.manageable else ""))
            if not view and not self.port_matches(port): item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.ports.addItem(item)
            item.setSelected(port.name in selected and bool(item.flags()))
        if view: self.ports.show_cards([(name, len(list(ports))) for name, ports in groupby(values, key=group_name)])
        else: self.ports.show_panel(members)
        parts = [f"{count} {word}{'s' * (count != 1)}" for count, word in ((len(self.changes.ports), "port"), (len(self.changes.bundles), "bundle"), (len(self.changes.system), "switch-wide setting"), (len(self.changes.vlans) + len(self.changes.removed), "VLAN")) if count]
        self.pending.setText("Waiting to be applied: " + " and ".join(parts) if parts else "No changes waiting")
        used = sorted({int(port.vlan) for port in self.device.ports.values() if port.vlan.isdigit()})
        statuses = {port.status for port in self.device.ports.values()}
        key = [led(colors[n]) + escape(f"{n} {self.device.vlans.get(n, '')}".strip()) for n in used[:14]] + ([f"{len(used) - 14} more VLANs"] if len(used) > 14 else [])
        if any(port.vlan == "trunk" for port in self.device.ports.values()): key.append(led(TRUNK) + "T&nbsp;trunk")
        key += ["No plug: no link"] + ["× turned off"] * ("disabled" in statuses) + [led(ERROR) + "!&nbsp;error"] * ("err-disabled" in statuses)
        if any(port.neighbors for port in self.device.ports.values()): key.append(f"<span style='color:{CABLE}'>●</span>&nbsp;neighbor known")
        self.legend.setText("&nbsp;&nbsp;&nbsp; ".join(key + ["* change waiting"] * bool(self.changes.ports or bundling)))
        self.selection_changed()

    def port_matches(self, port):
        needle = self.search.text().strip().lower()
        if not needle: return True
        words = [port.name, short(port.name), port.config["description"], port.vlan, port.status]
        for n in port.neighbors: words += [n.name, n.port, n.platform, n.address]
        if any(needle in word.lower() for word in words if word): return True
        digits = re.sub(r"[.:-]", "", needle)
        return len(digits) >= 4 and bool(re.fullmatch(r"[0-9a-f]+", digits)) and any(digits in re.sub(r"[.:-]", "", a.mac) for a in port.addresses or ())

    def connected_html(self, port):
        """Describe what is plugged in, for the port details."""
        rows = []
        for n in port.neighbors: rows += [("Device", n.name)] + [(title, value) for title, value in (("Type", n.platform), ("Address", n.address), ("Its port", n.port)) if value]
        if not port.neighbors: rows.append(("Neighbor", port.neighbor))
        html = rows_html(rows)
        if port.addresses is None: return html + "<p>Learned addresses: not read</p>"
        html += f"<p>Learned addresses: {len({a.mac for a in port.addresses}) or 'none'}</p>"
        lines = [f"{a.mac}  VLAN {a.vlan or '?'}" + (f"  via {a.via}" if a.via else "") for a in port.addresses[:24]]
        if len(port.addresses) > 24: lines.append(f"… and {len(port.addresses) - 24} more. All are listed under Output.")
        return html + f"<p style='color:{MUTED}'>" + "<br>".join(map(escape, lines)) + "</p>"

    def selection_changed(self):
        items = self.ports.selectedItems()
        if self.device and items:
            port = self.device.ports[items[0].data(Qt.ItemDataRole.UserRole)]
            self.details.setHtml(port_html(port, self.device.vlans, len(items), self.changes.ports.get(port.name), self.connected_html(port), member_of(self.device, port.name),
                                          [summary(patch, self.device, number) for number, patch in self.changes.bundles.items() if port.name in touched(self.device, ChangeSet(bundles={number: patch}))]))
        else: self.details.setHtml(f"<p style='color:{MUTED}'>Select a port to see its settings and what is plugged into it. Hold Ctrl or Shift, or drag, to select several.</p>")
        self.configure_button.setText(f"Configure {len(items)} ports…" if len(items) > 1 else "Configure port…")
        self.update_controls()

    def port_menu(self, pos):
        item = self.ports.itemAt(pos)
        if item and not item.isSelected():
            self.ports.clearSelection()
            item.setSelected(True)
        if self.ports.selectedItems(): self.configure()

    def selected_ports(self): return [item.data(Qt.ItemDataRole.UserRole) for item in self.ports.selectedItems()]

    def edit_bundle(self):
        """Stage a new bundle of the selected ports, or a change to the one they belong to."""
        if self.busy or not self.device: return
        names = self.selected_ports()
        bundle = next((b for n in names if (b := member_of(self.device, n))), None)
        staged = next((n for n, patch in self.changes.bundles.items() if set(names) & set(patch.get("ports", ()))), None)
        number = bundle.number if bundle else staged or next_number(self.device, self.changes)
        editor = BundleEditor(self.device, number, names, self.changes, self)
        if editor.exec() != QDialog.DialogCode.Accepted: return
        self.changes = editor.result_changes
        self.render_ports()

    def configure(self):
        if self.busy or not self.device: return
        names = self.selected_ports()
        if not names: return
        if self.device.bundle_edits and len({b.number for n in names if (b := member_of(self.device, n))}) == 1 and all(member_of(self.device, n) for n in names): self.edit_bundle(); return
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

    def document(self, device):
        """Remember what was read, and write the binder again when the user wants that."""
        try:
            findings = check(device).findings if hasattr(device, "vlans") and not isinstance(device, Equipment) and hasattr(device, "bundles") else ()
            self.store.remember(record(device, findings))
        except Exception as error: LOG.exception("The binder record was not kept"); self.status.setText(f"What was read could not be kept for the binder: {error}"); return
        def write():
            if self.closing: return
            problem = keep_current(self.store, self.topology)
            if problem: self.status.setText(problem)
        QTimer.singleShot(0, write)

    def check_health(self):
        if self.busy or not self.device or isinstance(self.device, Equipment): return
        device, service = self.device, self.service
        def ready(report):
            if self.busy: QTimer.singleShot(50, lambda: ready(report)); return
            dialog = HealthDialog(device, report, self.changes, self); dialog.exec()
            if not dialog.staged: return
            self.changes = dialog.changes; self.tabs.setCurrentIndex(0); self.render_ports()
            self.status.setText("Fixes staged. Choose Review and apply to see the exact commands.")
        self.run("Checking the switch…", lambda: service.health(device, self.standing[0] == "trial"), ready)

    def find_and_test(self):
        if self.busy or not self.device or isinstance(self.device, Equipment): return
        from .port_tests_ui import PortTestDialog
        chosen = self.selected_ports()
        dialog = PortTestDialog(self.service, self.device, chosen[0] if chosen else "", self); dialog.said.connect(self.transcript.appendPlainText)
        self.busy = True  # keeps the timers off the console while the dialog uses it
        try: dialog.exec()
        finally: self.busy = False; self.last_activity = time.monotonic(); self.update_controls()

    def replace_switch(self):
        if self.busy or not self.device or isinstance(self.device, Equipment): return
        if self.changes: QMessageBox.information(self, "Replace a switch", "Apply or discard the staged changes first."); return
        old = sources(self.store, self.device)
        if not old: QMessageBox.information(self, "Replace a switch", "Connect to the old switch once, so that the app can read its settings. Then connect to the new one and choose this again. If the old switch no longer works, it must have been read by this version of the app or a later one."); return
        from .replace_ui import ReplaceDialog
        dialog = ReplaceDialog(self.device, old, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.changes: return
        self.changes, r = dialog.changes, dialog.record; more = r.get("basics") or {}
        self.successor = (connected_serials(self.device) or self.device.model, Answers(r["name"], "", "", r["address"], more.get("gateway", ""), more.get("vlan", 1)))
        self.tabs.setCurrentIndex(0); self.render_ports()
        self.status.setText(f"The settings of {r['name']} are staged. Choose Review and apply, then First-time setup for the name, address and login.")

    def rescue_switch(self):
        if self.busy or self.provisioning.on_console: return
        from .rescue_ui import RescueDialog
        self.stop_probe()
        ports = [(f"{p.device} — {p.description}", p.device) for p in self.auto.ports.values()]
        if self.allow_simulation: ports.append(("Simulated switch • test fixture", None))
        if not ports: QMessageBox.information(self, "Rescue a locked switch", "Plug in the console cable first."); return
        def transport(port):
            made = SerialTransport(port or "Simulated", 9600, timeout=30)
            if port is None:
                from .rescue_demo import LockedSwitch
                made.serial, made.boot_quiet = LockedSwitch(), 0.2
            return made
        if self.service: self.disconnected("The session was closed for the rescue.")
        dialog = RescueDialog(ports, transport, self); dialog.port.setCurrentIndex(max(0, dialog.port.findData(self.source.currentData())))
        self.busy = True
        try: dialog.exec()
        finally: self.busy = False; self.update_controls()
        if dialog.connect_to: self.auto.release(dialog.connect_to); self.begin_attempt(dialog.connect_to, self.new_transport(dialog.connect_to, 9600), "auto", False)
        elif dialog.port.currentData(): self.auto.hold(dialog.port.currentData()); self.show_start()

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

    def live_or_simulated(self): return self.service is not None and (self.live_port is not None or self.service.transport.simulated)

    def stage_vlans(self, wanted):
        """Stage the VLANs of the network plan that this switch does not have yet."""
        if self.busy or not self.device or isinstance(self.device, Equipment): return
        import copy
        candidate, missing = copy.deepcopy(self.changes), {n: name for n, name in wanted.items() if n not in self.device.vlans}
        if not missing: QMessageBox.information(self, "Address plan", f"{self.device.hostname} already has every VLAN in the plan."); return
        candidate.vlans |= missing
        try: get_driver(self.device.driver_id).commands(candidate, self.device)
        except ValueError as error: QMessageBox.warning(self, "Cannot stage these VLANs", str(error)); return
        self.changes = candidate; self.render_ports(); self.tabs.setCurrentIndex(0)
        self.status.setText(f"{len(missing)} VLANs staged on {self.device.hostname}. Choose Review and apply to see the commands.")

    def undo_change(self, path):
        """Stage the opposite of an earlier change and open the normal review."""
        if self.busy or not path: return
        if not self.device or isinstance(self.device, Equipment): QMessageBox.information(self, "Undo", "Connect to the switch this change was made on first."); return
        if self.changes: QMessageBox.information(self, "Undo", "Apply or discard the staged changes first, so that the undo stands on its own."); return
        try: changes, notes = reverse(path, self.device)
        except ValueError as error: QMessageBox.warning(self, "Cannot undo this change", str(error)); return
        if notes: QMessageBox.information(self, "Part of this change stays", "\n\n".join(notes))
        self.changes = changes
        self.tabs.setCurrentIndex(0); self.render_ports(); self.preview_changes()

    def first_setup(self, last=None):
        if self.busy or not self.device or self.changes: return
        dialog = SetupDialog(self.device, last if isinstance(last, Answers) else self.successor[1] if self.successor and self.successor[0] == (connected_serials(self.device) or self.device.model) else None, self)
        if dialog.exec() != QDialog.DialogCode.Accepted: return
        answers, service = dialog.answers(), self.service
        def plan():
            try: return service.plan_setup(answers)
            except ValueError as error: return error
        def planned(result):
            if self.busy: QTimer.singleShot(50, lambda: planned(result)); return
            if isinstance(result, ValueError):
                QMessageBox.warning(self, "First-time setup", str(result)); self.first_setup(answers); return
            warnings = ["From now on the console asks for this login too. Make sure the password is written down."] if answers.lock_console else []
            note = result.device.persistence + (" Logging in with Telnet, which does not protect passwords, is turned off." if answers.remote else "") + " The password is hidden here and is never written to a log."
            review = ReviewDialog(self.target(result.device), result.shown, (("Current configuration", result.device.running),), note, warnings, self, "Review first-time setup")
            if review.exec() == QDialog.DialogCode.Accepted: self.run_device("Setting up the switch. Creating its key can take a few minutes on older models…", lambda: service.run_setup(result), self.applied)
        self.run("Checking what the switch supports…", plan, planned)

    def report_problem(self):
        device = self.device or self.provisioning.snapshot
        ReportDialog(lambda: compose(self.store.root, self.transcript.toPlainText(), device, re.sub("<[^>]+>|&nbsp;|■", " ", self.session.text()).strip()), self).exec()

    def target(self, device):
        how = "simulated" if self.service.transport.simulated else f"over the console cable on {self.live_port}" if self.live_port else "over SSH"
        return f"{device.hostname}, {device.platform}, {how}"

    def clear_changes(self):
        self.changes = ChangeSet()
        self.render_ports()
        self.update_controls()

    def preview_changes(self):
        self.run("Preparing the review…", lambda: self.service.preview(self.changes), self.show_preview)

    def show_preview(self, preview):
        # Queue the modal review until the worker has finished, so apply can start a new worker.
        from PySide6.QtCore import QTimer
        if self.busy:
            QTimer.singleShot(50, lambda: self.show_preview(preview))
            return
        known = self.device or preview.device  # what is plugged in was read earlier, not for the preview
        warnings = risks(known, preview.changes, own_macs(), not self.service.transport.simulated and not self.live_port)
        pages = (("What changes", preview.diff), ("Current configuration", preview.device.running))
        dialog = ReviewDialog(self.target(preview.device), preview.commands, pages, preview.device.persistence, warnings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.run_device("Applying and checking the change…", lambda: self.service.apply(preview), self.applied)

    def applied(self, result):
        device, path, warnings = result
        self.changes = ChangeSet()
        self.discovered(device)
        self.update_history()
        self.status.setText(f"Configuration verified. {'Warning: ' + ', '.join(warnings) if warnings else ''}{'Check that everything works, then write it to memory. ' if self.service.driver.save_command else ''}Backup: {path}")

    def save_startup(self):
        device, command = self.device, self.service.driver.save_command
        if QMessageBox.question(self, "Write to memory", f"Send this command to {device.hostname}?\n\n{command}\n\nThe settings it is using now will be loaded after every reboot, including changes made outside this app. If it asks whether to overwrite the old ones, the app answers yes. Staged changes that are not applied yet are not included.") != QMessageBox.StandardButton.Yes: return
        def saved(path):
            self.standing = ("kept", "")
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
        self.history.show_rows(self.store.history(), self.store.root)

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
    from .report import install
    opened = []
    install(data, lambda: opened and opened[0].crashed.emit())
    window = Window(Store(data), auto_connect=True); opened.append(window)
    window.show()
    if problems: QMessageBox.warning(window, "Command library not loaded", "These files in the libraries folder were skipped:\n\n" + "\n".join(problems))
    sys.exit(app.exec())


if __name__ == "__main__": main()

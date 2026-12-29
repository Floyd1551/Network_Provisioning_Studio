"""Take the pictures for docs/HOW_TO.md from the real window, connected to the simulated switch.

Run from the project folder: .venv\\Scripts\\python.exe tools/guide_images.py
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "windows"; os.environ["QT_SCALE_FACTOR"] = "1.5"
ROOT = Path(__file__).resolve().parents[1]; OUT = ROOT / "docs" / "images" / "how-to"
sys.path.insert(0, str(ROOT / "tests"))
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton, QCheckBox, QTreeWidget
import test_auto_window as fixture
from switch_configurator.app import STYLE, PortEditor
from switch_configurator.binder import record
from switch_configurator.dialogs import NewDeviceDialog, ReportDialog, ReviewDialog, SetupDialog
from switch_configurator.health_ui import HealthDialog
from switch_configurator.login_ui import LoginDialog
from switch_configurator.port_tests_ui import PortTestDialog
from switch_configurator.replace_ui import ReplaceDialog
from switch_configurator.rescue_ui import RescueDialog
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.topology import Link, Node, Subnet
from switch_configurator.transport import DemoTransport, LoginRequest

def after(widget): return widget, QPoint(widget.sizeHint().width() + 16, widget.height() // 2)


OK, NO, YES = QDialog.DialogCode.Accepted, QDialog.DialogCode.Rejected, QMessageBox.StandardButton.Yes
PORT, UPLINK = "GigabitEthernet1/0/5", "TenGigabitEthernet1/1/1"


class Pictures(fixture.AutoWindowTests):
    def setUp(self):
        super().setUp(); self.app.setStyle("Fusion"); self.app.setStyleSheet(STYLE); self.window.resize(1240, 780); OUT.mkdir(parents=True, exist_ok=True)

    def snap(self, name, target=None, marks=()):
        """Save one picture. Each mark is a widget, or (widget, point), and gets the next number."""
        target = target or self.window; status = self.window.status
        status.setText(re.sub(r"[A-Z]:\\.*\\backups\\", r"C:\\Users\\you\\AppData\\Local\\VisualSwitchConfigurator\\backups\\", status.text())); assert "\\Temp\\" not in status.text()  # no private paths
        for _ in range(12): self.app.processEvents()
        picture = target.grab(); p = QPainter(picture); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont("Segoe UI"); font.setPixelSize(15); font.setBold(True); p.setFont(font)
        for number, mark in enumerate(marks, 1):
            widget, point = mark if isinstance(mark, tuple) else (mark, QPoint(-2, mark.height() // 2))
            at = QPointF(widget.mapTo(target, point)); at.setX(min(max(at.x(), 14), target.width() - 14)); at.setY(min(max(at.y(), 14), target.height() - 14))
            p.setPen(QPen(QColor("#ffffff"), 2)); p.setBrush(QColor("#d6336c")); p.drawEllipse(at, 12, 12); p.drawText(QRectF(at.x() - 12, at.y() - 12, 24, 23), Qt.AlignmentFlag.AlignCenter, str(number))
        p.end(); assert picture.save(str(OUT / f"{name}.png")), name

    def dialog(self, name, answer, marks=lambda d: ()):
        """Stands in for exec(): shows the dialog, takes the picture and answers."""
        def run(d):
            d.show()
            if isinstance(d, ReviewDialog) and answer == OK: d.findChildren(QCheckBox)[0].setChecked(True)
            self.snap(name, d, marks(d)); d.hide(); return answer
        return run

    def button(self, parent, text): return next(b for b in parent.findChildren(QPushButton) if b.text().startswith(text))

    def settle(self): self.until(lambda: not self.window.busy and not self.window.changes)

    def pick(self, name):
        w = self.window; w.ports.clearSelection()
        item = next(i for i in (w.ports.item(n) for n in range(w.ports.count())) if i.data(Qt.ItemDataRole.UserRole) == name); item.setSelected(True); return item

    def test_everyday_use(self):
        w = self.window
        self.snap("start", marks=(w.start_page.picture, w.start_page.choose, (w.manual_button, QPoint(w.manual_button.width() // 2, w.manual_button.height() + 10))))
        login = LoginDialog(LoginRequest("login", "LAB-ACCESS-01", asks_username=True), w.broker.book, w.broker.last, "", w)
        self.dialog("login", NO, lambda d: (d.username, (d.name, QPoint(d.name.width() - 16, 18)), self.button(d, "Log in")))(login)
        self.plug(); w.ports.clearSelection()
        self.snap("device", marks=(after(w.metrics), (w.ports, QPoint(120, 20)), (w.legend, QPoint(625, 9)), (w.search, QPoint(w.search.width() - 18, 17)), (w.strip.steps[0], QPoint(115, 17))))
        self.tools()
        w.show_manual(True); self.snap("settings", marks=((w.source, QPoint(w.source.width() - 38, 16)), (w.baud, QPoint(w.baud.width() // 2, 38)), (w.platform, QPoint(w.platform.width() - 38, 16)), (w.connect_button, QPoint(w.connect_button.width() + 12, 17)), (w.auto_check, QPoint(-14, w.auto_check.height() // 2)), (w.terminal_button, QPoint(w.terminal_button.width() + 12, 17)))); w.show_manual(False)
        self.pick(PORT); self.snap("port", marks=((w.details, QPoint(190, 14)), w.configure_button))
        def edit(d):
            for key, value in (("description", "Front desk printer"), ("access_vlan", "10")): d.fields[key][0].setChecked(True); d.fields[key][1].setText(value)
            self.dialog("configure", OK, lambda d: (after(d.fields["description"][0]), (d.fields["description"][1], QPoint(d.fields["description"][1].width() - 18, 18)), self.button(d, "Stage")))(d); return OK
        with patch.object(PortEditor, "exec", edit): w.configure()
        self.assertTrue(w.changes); self.snap("staged", marks=((w.strip.steps[0], QPoint(115, 17)), w.preview_button, w.clear_button))
        with patch.object(ReviewDialog, "exec", self.dialog("review", OK, lambda d: ((d.findChildren(type(w.transcript))[0], QPoint(300, 24)), after(d.findChildren(QCheckBox)[0]), self.button(d, "Apply")))): w.preview_changes(); self.settle()
        self.pick(PORT); self.snap("trial", marks=((w.strip.steps[1], QPoint(120, 17)), w.undo_button, w.startup_button))
        with patch.object(QMessageBox, "question", return_value=YES): w.startup_button.click()
        self.until(lambda: w.standing[0] == "kept" and not w.busy); self.snap("saved", marks=((w.strip.steps[2], QPoint(140, 17)),))
        w.tabs.setCurrentWidget(w.history); w.history.list.setCurrentItem(w.history.list.topLevelItem(1)); self.snap("history", marks=((w.history.list, QPoint(155, 92)), (w.history.commands, QPoint(330, 24)), w.history.undo, w.history.open))
        w.tabs.setCurrentIndex(0); w.changes.ports[UPLINK] = {"enabled": False}; w.render_ports(); done = []
        def warn(d): done.append(self.dialog("warning", NO)(d)); return NO
        with patch.object(ReviewDialog, "exec", warn): w.preview_changes(); self.until(lambda: done and not w.busy)
        w.clear_changes();
        with patch.object(ReportDialog, "exec", self.dialog("report", OK, lambda d: ((d.text, QPoint(400, 24)), self.button(d, "Save")))): w.report_problem()
        page = w.topology; net = page.network; me = net.nodes[0]
        net.nodes += [Node("Internet", "internet"), Node("Home router", "router", "", "192.168.1.1/24"), Node("Storage", "server", "", "192.168.1.10/24"), Node("Printer", "printer"), Node("Door camera", "camera")]
        ids = {n.name: n.id for n in net.nodes}
        net.links += [Link(ids["Internet"], ids["Home router"]), Link(ids["Home router"], me.id, "LAN1", "Gi1/0/24")] + [Link(me.id, ids[k], p) for k, p in (("Storage", "Gi1/0/7"), ("Printer", "Gi1/0/5"), ("Door camera", "Gi1/0/9"))]
        net.subnets += [Subnet(1, "Home", "192.168.1.0/24"), Subnet(20, "Guests", "192.168.20.0/24")]
        w.tabs.setCurrentWidget(page); page.arrange(); page.items[me.id].setSelected(True)
        self.snap("plan", marks=(self.button(page, "Add device"), self.button(page, "Connect two"), self.button(page, "Tidy up"), (page.side, QPoint(page.side.width() - 24, 16)), self.button(page, "Save picture")))
        page.side.setCurrentIndex(1); self.snap("addresses", marks=(self.button(page, "Add network"), page.stage))

    def tools(self):
        """The Tools menu's windows, and the first page of a rescue."""
        w = self.window; self.snap("tools", marks=((w.tools_button, QPoint(w.tools_button.width() // 2, w.tools_button.height() + 10)),))
        done = []
        def health(d):
            tree = d.findChildren(QTreeWidget)[0]; item = next(i for i in tree.findItems("loop protection", Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive)); tree.setCurrentItem(item); done.append(self.dialog("health", NO, lambda d: (after(d.stage),))(d)); return NO
        with patch.object(HealthDialog, "exec", health): w.check_health(); self.until(lambda: done and not w.busy)
        def sfp(d):
            d.show(); d.tabs.setCurrentIndex(2); d.sfp_button.click(); self.until(lambda: d.task is None)
            d.table.selectRow(2); d.show_module(2)
            return self.dialog("sfp", NO, lambda d: (after(d.sfp_button), (d.table, QPoint(d.table.width() - 24, 110))))(d)
        with patch.object(PortTestDialog, "exec", sfp): w.find_and_test()
        old = record(w.device) | {"name": "OLD-ACCESS", "serials": ["FDO0000X000"]}
        service = Service(DemoTransport(new=True), Store(tempfile.mkdtemp())); service.connect()
        d = ReplaceDialog(service.discover_all(), [old], w)
        self.dialog("replace", NO, lambda d: ((d.source, QPoint(d.source.width() - 40, 17)), (d.table, QPoint(d.table.width() - 250, 60)), (d.notes, QPoint(d.notes.width() - 24, 60)), d.stage_button))(d)
        d = RescueDialog([("COM3 — USB Serial Port", "COM3")], None, w); d.owner.setChecked(True)
        self.dialog("rescue", NO, lambda d: (after(d.keep), after(d.owner), d.next))(d)

    def test_new_switch(self):
        self.respond.demo, w = DemoTransport(new=True), self.window; demo = self.respond.demo
        self.respond = lambda data: (lambda line: f"{line}\r\n{demo.command(line) if line else ''}\r\n{demo.host}#".encode())(data.decode().rstrip("\r"))
        self.dialog("new_device", OK, lambda d: (self.button(d, "Skip"),))(NewDeviceDialog(w)); self.plug()
        def fill(d):
            for box, text in ((d.name, "Office-SW1"), (d.username, "admin"), (d.password, "Rack-side7!"), (d.again, "Rack-side7!"), (d.address, "192.168.1.2/24"), (d.gateway, "192.168.1.1")): box.setText(text)
            return self.dialog("setup", OK, lambda d: (d.name, d.username, d.address, after(d.remote), self.button(d, "Review")))(d)
        with patch.object(SetupDialog, "exec", fill), patch.object(ReviewDialog, "exec", self.dialog("setup_review", OK)):
            w.setup_button.click(); self.until(lambda: w.device and w.device.hostname == "Office-SW1" and not w.busy)


if __name__ == "__main__":
    result = unittest.TextTestRunner().run(unittest.TestSuite([Pictures("test_everyday_use"), Pictures("test_new_switch")]))
    sys.exit(not result.wasSuccessful())

"""The stage, run, keep or undo flow, first-time setup, plan and report, driven through the window."""
import csv
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QCheckBox, QDialog, QInputDialog, QMessageBox
from switch_configurator import report
from switch_configurator.dialogs import NewDeviceDialog, ReportDialog, ReviewDialog, SetupDialog
from switch_configurator.first_setup import Answers
from switch_configurator.login_ui import LoginBroker
from switch_configurator.topology import Link, Node, Subnet, find
from switch_configurator.transport import DemoTransport, LoginRequest
import test_auto_window

GI, TE, PASSWORD = "GigabitEthernet1/0/", "TenGigabitEthernet1/1/", "Rack-side7!"
YES, OK = QMessageBox.StandardButton.Yes, QDialog.DialogCode.Accepted


class CycleTests(test_auto_window.AutoWindowTests):
    def apply(self, ports):
        self.window.changes.ports.update(ports); self.window.render_ports(); self.window.preview_changes(); self.settle()

    def settle(self): self.until(lambda: not self.window.busy and not self.window.changes)

    def test_try_undo_then_keep(self):
        w = self.window; self.plug(); reviews = []; original = w.device.ports[GI + "2"].config["description"]
        def accept(dialog): reviews.append(dialog); return OK
        with patch.object(ReviewDialog, "exec", accept):
            self.apply({GI + "2": {"description": "Trial"}})
            self.assertIn("on trial", w.strip.notes[1].text()); self.assertTrue(w.undo_button.isEnabled())
            w.undo_button.click(); self.settle()
            self.assertEqual(w.device.ports[GI + "2"].config["description"], original)
            self.apply({GI + "2": {"description": "Wanted"}})
        self.assertEqual(len(reviews), 3)
        with patch.object(QMessageBox, "question", return_value=YES): w.startup_button.click()
        self.until(lambda: "survive a reboot" in w.strip.notes[2].text() and not w.busy)
        self.assertFalse(w.undo_button.isEnabled()); self.assertIn("Wanted", self.respond.demo.saved)
        w.refresh(); self.until(lambda: not w.busy); self.assertIn("Written to memory", w.strip.notes[2].text())

    def test_history_explains_what_it_cannot_undo(self):
        w = self.window; self.plug()
        with patch.object(QMessageBox, "question", return_value=YES): w.startup_button.click()
        self.until(lambda: w.history.list.topLevelItemCount() == 1 and not w.busy)
        w.history.list.setCurrentItem(w.history.list.topLevelItem(0))
        self.assertFalse(w.history.undo.isEnabled()); self.assertIn("Nothing on the switch", w.history.why.text())

    def test_review_warns_about_the_uplink(self):
        w = self.window; self.plug(); seen = []
        def reject(dialog): seen.append((dialog, [c.text() for c in dialog.findChildren(QCheckBox)])); return QDialog.DialogCode.Rejected
        with patch.object(ReviewDialog, "exec", reject):
            w.changes.ports[TE + "1"] = {"enabled": False}; w.render_ports(); w.preview_changes(); self.until(lambda: seen and not w.busy)
        from PySide6.QtWidgets import QLabel
        texts = " ".join(l.text() for l in seen[0][0].findChildren(QLabel, "warning"))
        self.assertIn("leads to DIST-01", texts); self.assertIn("I read the warning", seen[0][1][0]); self.assertTrue(w.changes)

    def test_a_new_switch_is_set_up_over_the_cable(self):
        self.respond.demo, w = DemoTransport(new=True), self.window
        demo = self.respond.demo; self.respond = lambda data: (lambda line: f"{line}\r\n{demo.command(line) if line else ''}\r\n{demo.host}#".encode())(data.decode().rstrip("\r"))
        self.plug(); self.assertIn("looks like a new switch", w.status.text()); self.assertTrue(w.setup_button.isVisible())
        answers = Answers("Home-SW1", "floor", PASSWORD, "192.168.1.2/24", "192.168.1.1"); shown = []
        with patch.object(SetupDialog, "exec", return_value=OK), patch.object(SetupDialog, "answers", return_value=answers), patch.object(ReviewDialog, "exec", lambda d: shown.append(d) or OK):
            w.setup_button.click(); self.until(lambda: w.device and w.device.hostname == "Home-SW1" and not w.busy)
        self.assertEqual(demo.users, {"floor": PASSWORD}); self.assertNotIn(PASSWORD, w.transcript.toPlainText()); self.critical.assert_not_called()
        self.assertIn("on trial", w.strip.notes[1].text()); self.assertFalse(w.undo_button.isEnabled())

    def test_setup_form_explains_mistakes(self):
        self.plug(); dialog = SetupDialog(self.window.device); self.addCleanup(dialog.deleteLater)
        for box, text in ((dialog.name, "SW1"), (dialog.username, "me"), (dialog.password, PASSWORD), (dialog.again, "other"), (dialog.address, "192.168.1.2/24")): box.setText(text)
        dialog.accept(); self.assertIn("different", dialog.error.text()); self.assertFalse(dialog.result())
        dialog.again.setText(PASSWORD); dialog.accept(); self.assertTrue(dialog.result())

    def test_the_new_device_question_reaches_the_user(self):
        broker = self.window.broker; answers = []
        for button in ("accept", "reject"):
            thread = threading.Thread(target=lambda: answers.append(broker.ask(LoginRequest("setup"), lambda: False))); thread.start()
            self.until(lambda: isinstance(broker.dialog, NewDeviceDialog)); getattr(broker.dialog, button)(); self.until(lambda: not thread.is_alive())
        self.assertIsNotNone(answers[0]); self.assertIsNone(answers[1]); self.assertFalse(broker.used)

    def test_the_plan_fills_itself_and_feeds_the_switch(self):
        w = self.window; page = w.topology; self.plug()
        self.assertIsNotNone(find(page.network, "DIST-01")); count = len(page.network.nodes)
        page.network.nodes.append(Node("Printer", "printer")); page.network.links.append(Link(page.network.nodes[0].id, page.network.nodes[-1].id)); page.network.subnets += [Subnet(1, "Old", "192.168.1.0/24"), Subnet(40, "Guest Wi-Fi", "192.168.40.0/24")]; page.changed()
        w.tabs.setCurrentWidget(page); page.items[page.network.nodes[-1].id].setSelected(True)
        page.fields["model"].setText("LaserJet"); page.fields["model"].editingFinished.emit(); self.assertEqual(page.network.nodes[-1].model, "LaserJet")
        self.until(lambda: page.inspector.currentIndex() == 1)
        self.assertTrue(page.stage.isEnabled()); page.stage.click()
        self.assertEqual((w.changes.vlans, w.tabs.currentIndex()), ({40: "Guest_Wi-Fi"}, 0))
        from switch_configurator.topology_ui import TopologyPage
        again = TopologyPage(self.store); self.addCleanup(again.deleteLater); self.assertEqual(len(again.network.nodes), count + 1)
        self.assertFalse(again.picture().isNull()); again.network.nodes[0].notes = "=1+1"; file = self.store.root / "list.csv"; again.write_list(file)
        with open(file, encoding="utf-8-sig") as text: self.assertTrue(any(cell.startswith("'=1+1") for row in csv.reader(text) for cell in row))

    def test_the_plan_can_be_left_alone(self):
        self.window.topology.auto.setChecked(False); self.plug(); self.assertEqual(self.window.topology.network.nodes, [])

    def test_networks_are_kept_apart(self):
        page = self.window.topology
        with patch.object(QInputDialog, "getText", return_value=("Lab", True)): page.new()
        self.assertEqual((page.name, page.network.nodes), ("Lab", []))
        with patch.object(QMessageBox, "question", return_value=YES): page.delete()
        self.assertEqual(page.name, "My network")

    def test_the_report_has_no_passwords(self):
        self.plug(); w = self.window; w.transcript.appendPlainText("username bob secret 5 $1$abcd$efgh\nsnmp-server community hunter2 RO"); made = []
        with patch.object(ReportDialog, "exec", lambda d: made.append(d.text.toPlainText())): w.rail.report.click()
        self.assertIn(w.device.model, made[0]); self.assertNotIn("hunter2", made[0]); self.assertNotIn("efgh", made[0])


class ReportTests(unittest.TestCase):
    def test_secrets_of_every_brand_are_removed(self):
        for line in ("enable secret 5 $1$x$SECRETX", "username a privilege 15 secret SECRETX", " password 7 SECRETX", "snmp-server community SECRETX RO", "snmp-server host 10.0.0.1 version 2c SECRETX", "neighbor 1.1.1.1 password SECRETX",
                     "crypto isakmp key SECRETX address 0.0.0.0", "set password ENC SECRETXabc+/==", "    set psksecret SECRETX", 'encrypted-password "$6$a$SECRETX"; ## SECRET-DATA', "wpa2-pre-shared-key=SECRETX", "set private-key=SECRETX",
                     "local-user admin password irreversible-cipher SECRETX", 'password manager user-name "admin" sha1 "SECRETX"', "radius-server key SECRETX", "ntp authentication-key 1 md5 SECRETX", "key-string SECRETX", '{"api_key": "SECRETX"}', "<key>SECRETX</key>",
                     "ip ospf message-digest-key 1 md5 SECRETX", "-----BEGIN RSA PRIVATE KEY-----\nSECRETX\n-----END RSA PRIVATE KEY-----", "certificate self-signed 01\n  SECRETX 0202\n  quit"):
            with self.subTest(line): self.assertNotIn("SECRETX", report.redact(line))
        for line in ("interface GigabitEthernet1/0/1", " switchport access vlan 10", "crypto key generate rsa", "ip address 10.0.0.1 255.255.255.0"): self.assertEqual(report.redact(line), line)

    def test_unhandled_errors_are_logged_without_secrets(self):
        import faulthandler, tempfile
        before, hooks, told = list(report.LOG.handlers), (sys.excepthook, threading.excepthook), []
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            try:
                report.install(folder, lambda: told.append(1))
                try: raise RuntimeError("Device rejected username x secret SECRETX")
                except RuntimeError as error: sys.excepthook(type(error), error, error.__traceback__)
                text = report.compose(folder)
            finally:
                faulthandler.disable(); report.install.crash.close(); sys.excepthook, threading.excepthook = hooks
                for handler in list(report.LOG.handlers): report.LOG.removeHandler(handler); handler.close()
                for handler in before: report.LOG.addHandler(handler)
        self.assertEqual(told, [1]); self.assertIn("Device rejected", text); self.assertNotIn("SECRETX", text)


for name in dir(test_auto_window.AutoWindowTests):
    if name.startswith("test_") and name not in vars(CycleTests): setattr(CycleTests, name, None)
del name

if __name__ == "__main__": unittest.main()

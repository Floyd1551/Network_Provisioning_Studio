import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import time
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QDialog
from switch_configurator.app import Window
from switch_configurator.vendors.library import Equipment
from switch_configurator.library_demo import PowerDemo
from switch_configurator.storage import Store


class EquipmentWindowTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        # Qt prints errors raised in its callbacks instead of failing the test.
        self.errors = []; hook = patch("sys.excepthook", lambda *error: self.errors.append(error)); hook.start(); self.addCleanup(hook.stop)
        self.addCleanup(lambda: self.assertEqual(self.errors, []))
        self.folder = tempfile.TemporaryDirectory()
        self.window = Window(Store(self.folder.name), allow_simulation=True); self.window.show(); self.view = self.window.equipment

    def tearDown(self):
        self.window.close(); self.until(lambda: not self.window.isVisible()); self.window.deleteLater(); self.folder.cleanup()

    def until(self, condition, seconds=10):
        end = time.monotonic() + seconds
        while not condition() and time.monotonic() < end: self.app.processEvents(); time.sleep(.003)
        self.assertTrue(condition())

    def connect(self, ident):
        self.window.platform.setCurrentIndex(self.window.platform.findData(ident)); self.window.connect_device()
        self.until(lambda: not self.window.busy); self.app.processEvents()

    def choose(self, *keys):
        for i in range(self.view.items.count()): self.view.items.item(i).setSelected(self.view.items.item(i).data(256) in keys)

    def test_power_strip_shows_outlets_and_turns_one_off(self):
        self.connect("apc_rpdu")
        self.assertIsInstance(self.window.device, Equipment)
        self.assertEqual((self.window.workspaces.currentIndex(), self.view.items.count()), (1, 24))
        self.assertFalse(self.view.buttons["outlet_off"].isEnabled())
        self.choose("3"); self.assertTrue(self.view.buttons["outlet_off"].isEnabled())
        with patch("switch_configurator.equipment_ui.ActionReview.exec", return_value=QDialog.DialogCode.Rejected): self.view.buttons["outlet_off"].click()
        self.assertEqual(self.window.service.transport.outlets["3"][1], "On")
        with patch("switch_configurator.equipment_ui.ActionReview.exec", return_value=QDialog.DialogCode.Accepted): self.view.buttons["outlet_off"].click()
        self.until(lambda: not self.window.busy)
        self.assertEqual((self.window.service.transport.outlets["3"][1], self.view.keys()), ("Off", ["3"]))
        self.assertIn("done and confirmed", self.window.connection_activity.text.text())

    def test_sections_filter_and_actions_follow_the_library(self):
        self.connect("cisco_aireos")
        self.assertEqual([self.view.section.itemText(i) for i in range(3)], ["Access points (3)", "Wireless networks (3)", "Ports (3)"])
        self.assertTrue(self.view.buttons["ap_rename"].isVisible()); self.assertFalse(self.view.buttons["wlan_off"].isVisible())
        self.choose("AP-LOBBY", "AP-OFFICE"); self.assertFalse(self.view.buttons["ap_rename"].isEnabled())
        self.view.section.setCurrentIndex(1); self.view.search.setText("guest"); self.assertEqual(self.view.items.count(), 1)

    def test_console_server_settings_are_read_then_changed(self):
        self.connect("lantronix_slc"); speed = lambda: self.view.buttons["port_speed"]
        self.choose("2"); self.assertTrue(self.view.read.isVisible()); self.assertFalse(speed().isEnabled()); self.assertTrue(self.view.buttons["port_rename"].isEnabled())
        self.view.read.click(); self.until(lambda: not self.window.busy); self.app.processEvents()
        self.assertIn("Speed: 9600", self.view.details.toPlainText()); self.assertIn("SSH port: 3002", self.view.details.toPlainText()); self.assertEqual(self.window.status.text(), "Settings read."); self.assertTrue(speed().isEnabled())
        with patch("switch_configurator.app.QInputDialog.getItem", return_value=("115200", True)) as asked, patch("switch_configurator.equipment_ui.ActionReview.exec", return_value=QDialog.DialogCode.Accepted): speed().click()
        self.assertEqual(asked.call_args[0][4], 3)
        self.until(lambda: not self.window.busy); self.assertEqual(self.window.service.transport.ports[2]["baud"], "115200")
        self.assertIn("done and confirmed", self.window.connection_activity.text.text())

    def test_ups_actions_need_no_selection(self):
        self.connect("apc_ups"); self.assertFalse(self.view.read.isVisible()); self.assertTrue(self.view.buttons["ups_test"].isEnabled())
        with patch("switch_configurator.equipment_ui.ActionReview.exec", return_value=QDialog.DialogCode.Accepted): self.view.buttons["ups_test"].click()
        self.until(lambda: not self.window.busy)
        self.assertTrue(self.window.service.transport.tested); self.assertIn("Check the equipment itself", self.window.connection_activity.text.text())

    def test_switching_between_device_types(self):
        self.connect("apc_rpdu"); self.connect("hpe_comware")
        self.assertEqual((self.window.workspaces.currentIndex(), self.window.ports.count()), (0, 28))
        self.connect("cisco_aireos"); self.window.disconnect_device()
        self.assertEqual((self.window.workspaces.currentIndex(), self.window.device), (2, None))

    def test_failed_action_leaves_the_old_state_unusable(self):
        self.connect("apc_rpdu"); self.choose("1")
        self.window.service.transport.outlets["1"][1] = "Off"
        with patch("switch_configurator.equipment_ui.ActionReview.exec", return_value=QDialog.DialogCode.Accepted), patch("switch_configurator.app.QMessageBox.critical") as shown:
            self.view.buttons["outlet_off"].click(); self.until(lambda: not self.window.busy)
        self.assertIn("Nothing was sent", shown.call_args[0][2]); self.assertIsNone(self.window.device)


if __name__ == "__main__": unittest.main()

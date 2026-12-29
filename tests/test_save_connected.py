"""Saving and capturing the device that is connected now, from the Saved page."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from switch_configurator.app import Window
from switch_configurator.inventory import DeviceProfile
from switch_configurator.inventory_ui import ProfileEditor
from switch_configurator.storage import Store
from fake_stack import Stack


class SaveConnectedTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.folder = tempfile.TemporaryDirectory(); self.stack = Stack(1)
        self.window = Window(Store(self.folder.name), allow_simulation=True); self.window.show(); self.saved = self.window.saved_devices
        self.told = []; note = patch.object(QMessageBox, "information", lambda *a: self.told.append(a[2])); note.start(); self.addCleanup(note.stop)

    def tearDown(self):
        self.window.close(); self.until(lambda: not self.window.isVisible()); self.window.deleteLater(); self.folder.cleanup()

    def until(self, condition, seconds=10):
        end = time.monotonic() + seconds
        while not condition() and time.monotonic() < end: self.app.processEvents(); time.sleep(.003)
        self.assertTrue(condition())

    def connect(self):
        with patch("switch_configurator.app.DemoTransport", return_value=self.stack): self.window.connect_device()
        self.until(lambda: not self.window.busy)
        self.stack.simulated, self.stack.port = False, "COM3"
        self.window.tabs.setCurrentWidget(self.saved); self.window.update_controls(); self.app.processEvents()

    def save(self, change=lambda dialog: None):
        def accept(dialog): change(dialog); dialog.validate_accept(); return dialog.result()
        with patch.object(ProfileEditor, "exec", accept): self.saved.save_button.click()

    def test_buttons_wait_for_a_device(self):
        self.assertFalse(self.saved.save_button.isEnabled() or self.saved.capture_button.isEnabled())
        self.connect()
        self.assertTrue(self.saved.save_button.isEnabled() and self.saved.capture_button.isEnabled())

    def test_details_are_filled_in_and_the_capture_is_linked(self):
        self.connect(); self.save(); self.until(lambda: not self.window.busy)
        device, = self.saved.inventory.all()
        self.assertEqual((device.name, device.platform, device.transport, device.host, device.model, device.firmware), ("LAB-3750X", "cisco_ios", "Serial", "COM3", "WS-C3750X-48P-S", "15.2(4)E10"))
        folder = Path(self.saved.inventory.captures()[device.id])
        self.assertEqual(json.loads((folder / "report.json").read_text())["hostname"], "LAB-3750X")
        item = self.saved.tree.topLevelItem(0); self.assertRegex(item.text(7), r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
        self.saved.tree.setCurrentItem(item); self.assertTrue(self.saved.open_button.isEnabled())
        self.assertIn(str(folder), self.told[-1])

    def test_saving_again_updates_the_same_device_and_keeps_its_site(self):
        self.connect(); self.save(lambda dialog: dialog.fields["site"].setText("Home")); self.until(lambda: not self.window.busy)
        self.stack.port = "COM5"; self.save(); self.until(lambda: not self.window.busy)
        device, = self.saved.inventory.all(); self.assertEqual((device.site, device.host), ("Home", "COM5"))

    def test_progress_shows_on_the_saved_page_while_capturing(self):
        self.connect(); gate = threading.Event(); self.addCleanup(gate.set)
        self.stack.hook = lambda command: gate.wait(5)
        self.assertFalse(self.saved.progress.isVisible())
        self.saved.capture_button.click(); self.until(lambda: self.saved.progress.isVisible())
        self.assertTrue(self.saved.progress.bar.isVisible() and self.saved.progress.text.text()); self.assertFalse(self.saved.capture_button.isEnabled())
        gate.set(); self.until(lambda: not self.window.busy); self.assertFalse(self.saved.progress.isVisible())

    def test_ssh_details_come_without_a_password(self):
        options = dict(host="192.0.2.9", port=2222, username="floor", password="", secret="", alt_key_file="C:/keys")
        service = SimpleNamespace(transport=SimpleNamespace(options=options), driver=SimpleNamespace(id="cisco_asa"))
        profile = self.window.session_profile(service, SimpleNamespace(hostname="FW", model="ASA5505"), True)
        self.assertEqual((profile.platform, profile.transport, profile.host, profile.port, profile.username, profile.trust_file), ("cisco_asa", "SSH", "192.0.2.9", 2222, "floor", "C:/keys"))

    def test_saved_console_connections_load_for_routers_and_equipment(self):
        for platform, chosen in (("cisco_asa", "auto"), ("apc_ups", "apc_ups")):
            with patch.object(QMessageBox, "warning") as warning: self.window.load_saved_connection(DeviceProfile("X", platform, "COM7", transport="Serial"), {})
            warning.assert_not_called(); self.assertEqual((self.window.source.currentData(), self.window.platform.currentData()), ("COM7", chosen))


if __name__ == "__main__": unittest.main()

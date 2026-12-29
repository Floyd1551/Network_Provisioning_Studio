import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QMessageBox
from switch_configurator.app import Window
from switch_configurator.storage import Store
from switch_configurator.transport import DemoTransport
from fake_console import FakeConsole


class Switch:
    """The simulated Catalyst behind a scripted serial console."""
    def __init__(self, host="LAB-ACCESS-01"): self.demo, self.host = DemoTransport(), host
    def __call__(self, data):
        command = data.decode().rstrip("\r")
        output = self.demo.command(command).replace("LAB-ACCESS-01", self.host) if command else ""
        return f"{command}\r\n{output}\r\n{self.host}#".encode()


def cable(device="COM3", serial="A1"):
    return SimpleNamespace(device=device, description="USB Serial Port", vid=0x0403, pid=0x6001, serial_number=serial, location=None)


class AutoWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(folder.cleanup)
        self.ports, self.opened, self.respond = [], [], Switch()
        self.open_error, self.baud = None, 9600
        def open_port(*args, **kwargs):
            self.opened.append(args[0])
            if self.open_error: raise self.open_error
            console = FakeConsole(lambda data: self.respond(data), baud=self.baud)
            self.console = console
            return console
        for target, value in (("serial.tools.list_ports.comports", lambda: list(self.ports)), ("serial.Serial", open_port)):
            p = patch(target, side_effect=value); p.start(); self.addCleanup(p.stop)
        self.bad = []
        p = patch("switch_configurator.activity.bad_cables", side_effect=lambda: list(self.bad)); p.start(); self.addCleanup(p.stop)
        for name in ("critical", "warning", "information"):
            p = patch.object(QMessageBox, name); setattr(self, name, p.start()); self.addCleanup(p.stop)
        p = patch("switch_configurator.terminal.TerminalDialog"); self.terminal = p.start(); self.addCleanup(p.stop)
        self.store = Store(folder.name)
        self.window = Window(self.store, auto_connect=True)
        self.window.poll_timer.setInterval(20)
        self.addCleanup(self.shut)
        self.window.show(); self.until(lambda: not self.window.busy)

    def shut(self):
        self.window.close(); self.until(lambda: not self.window.isVisible())

    def until(self, condition, seconds=12):
        end = time.monotonic() + seconds
        while not condition() and time.monotonic() < end:
            self.app.processEvents(); time.sleep(0.002)
        self.assertTrue(condition(), self.window.connection_activity.text.text())

    def text(self): return self.window.connection_activity.text.text()

    def connected(self): return self.window.device is not None and not self.window.busy

    def plug(self):
        self.ports = [cable()]; self.until(self.connected)

    def test_plugging_in_connects_without_a_click(self):
        self.baud = 115200
        self.plug()
        self.assertEqual(self.window.device.hostname, "LAB-ACCESS-01")
        self.assertEqual(self.window.live_port, "COM3")
        self.assertEqual(self.store.setting("bauds"), {"0403:6001:A1": 115200})
        self.critical.assert_not_called()

    def test_unplug_goes_offline_and_staged_changes_return(self):
        self.plug()
        name = next(iter(self.window.device.ports))
        self.window.changes.ports[name] = {"description": "Kept"}
        self.ports = []; self.until(lambda: self.window.device is None)
        self.assertIn("unplugged", self.text().lower())
        self.assertFalse(self.window.changes.ports)
        self.plug()
        self.assertEqual(self.window.changes.ports, {name: {"description": "Kept"}})

    def test_staged_changes_do_not_move_to_another_switch(self):
        self.plug()
        name = next(iter(self.window.device.ports))
        self.window.changes.ports[name] = {"description": "Kept"}
        self.ports = []; self.until(lambda: self.window.device is None)
        self.respond = Switch("OTHER-SW"); self.plug()
        self.assertFalse(self.window.changes.ports)

    def test_silent_port_is_quiet_and_leaves_controls_usable(self):
        with patch("switch_configurator.transport.detect_baud", return_value=None):
            self.ports = [cable()]
            self.until(lambda: "COM3" in self.window.auto.retry_at)
        self.assertFalse(self.window.busy)
        self.critical.assert_not_called()
        self.assertIn("No device answering on COM3", self.text())
        self.window.auto.retry_at["COM3"] = 0
        self.until(self.connected)

    def test_port_in_use_is_explained_without_a_popup(self):
        self.open_error = OSError("could not open port 'COM3': PermissionError(13, 'Access is denied.', None, 5)")
        self.ports = [cable()]
        self.until(lambda: "another program" in self.text())
        self.critical.assert_not_called()

    def test_unknown_device_opens_terminal_once(self):
        self.respond = lambda data: b"\r\nSome gadget menu ready, choose option ? "
        self.ports = [cable()]
        self.until(lambda: self.terminal.called)
        self.assertEqual(self.terminal.call_args.args[:2], ("COM3", 9600))
        end = time.monotonic() + 0.4
        self.until(lambda: time.monotonic() > end)
        self.assertEqual(self.terminal.call_count, 1)
        self.critical.assert_not_called()

    def test_ignored_port_and_switched_off_are_not_opened(self):
        self.window.auto.ignore("0403:6001:A1", True)
        self.ports = [cable()]
        self.until(lambda: self.window.source.findData("COM3") >= 0)
        end = time.monotonic() + 0.3; self.until(lambda: time.monotonic() > end)
        self.assertEqual(self.opened, [])
        self.window.source.setCurrentIndex(self.window.source.findData("COM3"))
        self.window.auto_check.setChecked(False)
        self.window.ignore_button.click()
        self.assertEqual(self.store.setting("ignored_ports"), [])
        end = time.monotonic() + 0.3; self.until(lambda: time.monotonic() > end)
        self.assertEqual(self.opened, [])
        self.assertIs(self.store.setting("auto_connect"), False)

    def test_cancel_stops_an_attempt_and_waits_for_the_user(self):
        self.respond = lambda data: b"\r\nUsername: "
        self.ports = [cable()]
        self.until(lambda: self.window.broker.dialog is not None)
        self.assertEqual(self.window.connect_button.text(), "Cancel")
        self.window.connect_button.click()
        self.until(lambda: not self.window.busy)
        self.assertIsNone(self.window.broker.dialog)
        self.assertIn("COM3", self.window.auto.held)
        self.critical.assert_not_called(); self.terminal.assert_not_called()

    def test_unplug_during_login_recovers_on_replug(self):
        self.respond = lambda data: b"\r\nUsername: "
        self.ports = [cable()]
        self.until(lambda: self.window.broker.dialog is not None)
        self.ports = []
        self.until(lambda: not self.window.busy and not self.window.auto.ports)
        self.respond = Switch(); self.plug()

    def test_moved_cable_is_noticed(self):
        self.plug()
        self.respond = Switch("OTHER-SW")
        self.window.check_link()
        self.until(lambda: self.connected() and self.window.device.hostname == "OTHER-SW")

    def test_second_cable_after_a_failed_session_releases_the_first(self):
        self.plug(); first = self.console
        self.window.run("Reading…", lambda: 1 / 0, lambda _: None)
        self.until(lambda: not self.window.busy)
        self.assertTrue(self.window.disconnect_button.isEnabled())
        self.ports = [cable(), cable("COM4", "B2")]
        self.until(self.connected)
        self.assertEqual(self.window.live_port, "COM4")
        self.assertFalse(first.is_open)

    def test_device_found_while_busy_is_tried_again(self):
        self.ports = [cable()]
        self.until(lambda: self.window.probe is not None)
        self.window.busy = True
        self.until(lambda: self.window.probe is None)
        self.assertNotIn("None", self.text())
        self.assertFalse(self.console.is_open)
        self.window.busy = False
        self.until(self.connected)

    def test_disconnect_releases_port_and_stays_off(self):
        self.plug(); console = self.console
        self.window.disconnect_button.click()
        self.assertFalse(console.is_open); self.assertIsNone(self.window.device)
        count = len(self.opened); end = time.monotonic() + 0.3
        self.until(lambda: time.monotonic() > end)
        self.assertEqual(len(self.opened), count)


if __name__ == "__main__": unittest.main()

"""Cables without a driver, the reason a port was stopped, and devices the app does not know."""
import unittest
from unittest.mock import patch
from switch_configurator import port_errors, survey
from switch_configurator.cables import MISSING, bad_cable
from switch_configurator.console_probe import Cancelled
from switch_configurator.transport import DemoTransport, SerialTransport
from switch_configurator.service import Service
from switch_configurator.unknown_ui import UnknownDialog
from switch_configurator.vendors.library import read_only
from fake_console import FakeConsole
import test_auto_window as fixture

CONFIG = "hostname LAB\nusername admin password 7 0822455D0A16\nsnmp-server community hush ro\nenable secret 5 $1$abcd$efghijkl"


class Planet:
    """An unknown switch that pages its answers and asks for a login after being told to log out."""
    def __init__(self, prompt="PLANET-SW#", logout_after=None): self.prompt, self.sent, self.logout_after, self.rest = prompt, [], logout_after, None
    def __call__(self, data):
        if self.rest is not None:
            rest, self.rest = self.rest, None
            return b"\r" + rest.encode() + b"\r\n" + self.prompt.encode()
        line = data.decode().strip("\r"); self.sent.append(line)
        if self.logout_after and len(self.sent) > self.logout_after: return b"\r\nUsername: "
        if line == "show version": return f"{line}\r\nPLANET Technology WGSW-28040\r\n{self.prompt}".encode()
        if line == "show running-config":
            self.rest = CONFIG
            return f"{line}\r\nfirst page\r\n--More--".encode()
        return (f"{line}\r\n% Unknown command\r\n" if line else "\r\n").encode() + self.prompt.encode()


class SurveyTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(survey, "QUIET", 0.3); p.start(); self.addCleanup(p.stop)

    def collect(self, respond):
        self.console = FakeConsole(respond); transport = SerialTransport("COM3", 9600, timeout=0.4)
        with patch("serial.Serial", return_value=self.console): return survey.collect(transport)

    def test_only_read_only_commands_are_sent(self):
        device = Planet(); answers = self.collect(device)
        self.assertEqual([command for command, _ in answers], list(survey.SHOW))
        for command in survey.SHOW + survey.DISPLAY: self.assertTrue(command == "?" or read_only(command), command)
        self.assertLessEqual(set(device.sent), set(survey.SHOW) | {""})
        self.assertFalse(self.console.is_open)

    def test_paged_answer_is_complete_and_secrets_are_hidden(self):
        answers = self.collect(Planet())
        config = dict(answers)["show running-config"]
        self.assertIn("first page", config); self.assertIn("hostname LAB", config); self.assertNotIn("--More--", config)
        text = survey.compose(answers, 9600)
        self.assertIn("Looks like: Planet switch", text); self.assertIn("hostname LAB", text)
        for secret in ("0822455D0A16", "hush", "efghijkl"): self.assertNotIn(secret, text)

    def test_unfamiliar_prompt_is_read_too(self):
        answers = self.collect(Planet("[PLANET v2] main>"))
        self.assertIn("WGSW-28040", dict(answers)["show version"])

    def test_nothing_is_typed_at_a_login(self):
        device = Planet(logout_after=4); answers = self.collect(device)
        self.assertEqual(answers[-1][0], "(stopped)")
        self.assertEqual(set(device.sent[4:]), {device.sent[4], ""})
        with self.assertRaises(RuntimeError): self.collect(lambda data: b"\r\nlogin: ")
        self.assertEqual({data.strip(b"\r") for data in self.console.written}, {b""})

    def test_menu_is_refused(self):
        with self.assertRaises(RuntimeError): self.collect(lambda data: b"\r\nMain menu, choose option ? ")
        self.assertEqual({data.strip(b"\r") for data in self.console.written}, {b""})

    def test_unix_shell_gets_no_question_mark(self):
        sent = []
        def shell(data): sent.append(data.strip()); return data + b"\nLinux\r\nroot@box:~# "
        self.collect(shell); self.assertNotIn(b"?", sent); self.assertIn(b"uname -a", sent)

    def test_can_be_stopped(self):
        transport = SerialTransport("COM3", 9600, timeout=0.4)
        def respond(data): transport.cancel(); return b"\r\nSW# "
        with patch("serial.Serial", return_value=FakeConsole(respond)), self.assertRaises(Cancelled): survey.collect(transport)

    def test_brand_guesses(self):
        for text, brand in (("Cisco Adaptive Security Appliance Software Version 9.1", "Cisco ASA firewall"), ("Netgear M4300-28G", "Netgear switch"), ("EdgeSwitch 24-Port", "Ubiquiti EdgeSwitch"), ("mystery", "")):
            self.assertEqual(survey.guess(text), brand)


class CableTests(unittest.TestCase):
    def test_missing_driver_is_named(self):
        for ident in (r"FTDIBUS\VID_0403+PID_6001+A9PMR2I3A\0000", r"USB\VID_0403&PID_6001\A9PMR2I3"):
            cable = bad_cable(ident, MISSING); self.assertEqual(cable.maker, "FTDI"); self.assertIn("ftdichip.com", cable.advice)

    def test_working_and_unrelated_devices_are_left_out(self):
        self.assertIsNone(bad_cable(r"USB\VID_0403&PID_6001\A9", 0)); self.assertIsNone(bad_cable(r"USB\VID_046D&PID_C52B\5", 28)); self.assertIsNone(bad_cable(r"USB\ROOT_HUB30\4", 28))

    def test_other_faults_are_not_called_a_missing_driver(self):
        self.assertIn("code 10", bad_cable(r"USB\VID_067B&PID_2303\5", 10).advice); self.assertIn("Enable device", bad_cable(r"USB\VID_1A86&PID_7523\5", 22).advice)


class PortErrorTests(unittest.TestCase):
    TABLE = ("Port      Name               Status       Reason               Err-disabled Vlans\n"
             "Gi1/1/1                      err-disabled gbic-invalid\nGi1/1/2   uplink to core     err-disabled made-up")

    def test_table(self):
        found = port_errors.read(self.TABLE)
        self.assertEqual(found, {"GigabitEthernet1/1/1": "gbic-invalid", "GigabitEthernet1/1/2": "made-up"})
        self.assertIn("SFP module", port_errors.explain("gbic-invalid")); self.assertIn("made-up", port_errors.explain("made-up"))

    def test_asked_only_when_a_port_was_stopped(self):
        service = Service(DemoTransport(), None); device = service.connect()
        found = service.read_connected(device); found.add_to(device)
        self.assertEqual(device.ports["GigabitEthernet1/0/15"].metadata["stopped"], "bpduguard")
        for port in device.ports.values(): port.status = "connected"
        self.assertNotIn(port_errors.COMMAND, service.read_connected(device).outputs)


class WindowTests(unittest.TestCase):
    setUpClass, setUp = classmethod(lambda cls: fixture.AutoWindowTests.setUpClass.__func__(cls)), fixture.AutoWindowTests.setUp
    until, shut, connected, plug, text = (getattr(fixture.AutoWindowTests, name) for name in ("until", "shut", "connected", "plug", "text"))

    def test_missing_driver_shows_and_clears(self):
        page = self.window.start_page
        self.bad = [bad_cable(r"FTDIBUS\VID_0403+PID_6001+A9A\0000", MISSING)]
        self.until(lambda: page.title.text() == "Your cable needs a driver")
        self.assertTrue(page.manager.isVisible()); self.assertIn("FTDI", page.text.text())
        self.bad = []; self.until(lambda: page.title.text() == "Plug in a console cable"); self.assertFalse(page.manager.isVisible())

    def test_reason_is_shown_for_a_stopped_port(self):
        self.plug(); w = self.window
        next(w.ports.item(i) for i in range(w.ports.count()) if w.ports.item(i).text().startswith("Gi1/0/15")).setSelected(True)
        self.assertIn("bpduguard", w.details.toPlainText())

    def test_unknown_device_is_offered_and_collected(self):
        self.respond = Planet(); seen = []
        def exec_(dialog):
            dialog.show(); seen.append(dialog)
            dialog.collect.click(); self.until(lambda: dialog.save.isVisible()); dialog.hide(); return 0
        with patch.object(UnknownDialog, "exec", exec_), patch.object(survey, "QUIET", 0.3):
            self.ports = [fixture.cable()]; self.until(lambda: seen and seen[0].isHidden() and seen[0].text.toPlainText())
        self.assertIn("WGSW-28040", seen[0].text.toPlainText()); self.assertNotIn("hush", seen[0].text.toPlainText())
        self.assertEqual(seen[0].windowTitle(), "Device not supported yet"); self.assertFalse(self.console.is_open); self.terminal.assert_not_called()

    def test_terminal_is_still_one_click_away(self):
        self.respond = Planet()
        with patch.object(UnknownDialog, "exec", lambda dialog: UnknownDialog.TERMINAL):
            self.ports = [fixture.cable()]; self.until(lambda: self.terminal.called)


if __name__ == "__main__": unittest.main()

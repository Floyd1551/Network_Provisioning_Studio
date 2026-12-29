import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import re
import tempfile
import unittest
from unittest.mock import patch
from switch_configurator.provisioning.console import RouterSession, recognize
from switch_configurator.provisioning.demo import Demo
from switch_configurator.provisioning.model import Intent
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import Login, SerialTransport, console_state
from switch_configurator.vendors import identify
from fake_console import FakeConsole
import test_auto_window

PROMPT = {"ios_router": "LAB-ROUTER#", "cisco_asa": "LAB-ASA# ", "fortios": "LAB-FORTIGATE # ", "routeros": "[admin@MikroTik] > ", "junos_routing": "admin@LAB-SRX> ",
          "panos": "admin@LAB-PA(active)> ", "checkpoint": "LAB-GAIA> ", "sonicwall": "admin@LAB-SONICWALL> "}


class Router:
    """A simulated router behind its own console prompt, paging and echo habits."""
    def __init__(self, ident, login=("LAB login: ", "Password: ")):
        self.demo, self.ident, self.prompt = Demo(ident), ident, PROMPT[ident]
        self.waiting, self.given, self.pages, self.sent = list(login), [], [], []

    def page(self):
        text = "\r\n".join(self.pages.pop(0))
        return ("\r         \r" + text + ("\r\n--More-- " if self.pages else "\r\n" + self.prompt)).encode()

    def __call__(self, data):
        if self.pages: return self.page() if data == b" " else b""
        line = data.decode().rstrip("\r")
        if self.waiting:
            if line: self.given.append(line); self.waiting.pop(0)
            return ("\r\n" + (self.waiting[0] if self.waiting else self.prompt)).encode()
        if not line: return ("\r\n" + self.prompt).encode()
        self.sent.append(line)
        if self.ident == "checkpoint" and line == "enable": output = "CLINFR0329  Invalid command:'enable'."
        elif self.ident in ("panos", "checkpoint") and line in ("show version", "show system-info"): output = "Invalid syntax."
        else: output = self.demo.command(line)
        if self.ident == "fortios":
            lines = [line, *output.splitlines()]
            self.pages = [lines[i:i + 6] for i in range(0, len(lines), 6)]
            return self.page()
        echo = f"{line}\r\n" + (f"\x1b[K{self.prompt}{line}\r\n" if self.ident == "routeros" else "")
        return (echo + "\r\n".join(output.splitlines()) + "\r\n" + self.prompt * (2 if self.ident == "routeros" else 1)).encode()


class RouterConsoleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    def open(self, router, **options):
        transport = SerialTransport("COM9", None, timeout=2, login=lambda request: Login("admin", "pw"))
        with patch("serial.Serial", return_value=FakeConsole(router)): return Service(transport, self.store, **options).connect()

    def test_every_platform_opens_and_only_reads(self):
        for ident in PROMPT:
            with self.subTest(ident):
                router = Router(ident); session = self.open(router)
                self.assertIsInstance(session, RouterSession)
                self.assertEqual(session.snapshot.platform, ident)
                self.assertTrue(session.snapshot.interfaces)
                allowed = r"(?:show|get) |enable$|/system resource print$|/export terse$|/interface print |terminal length 0$|terminal pager 0$|set cli (?:pager off|screen-)|set clienv rows 0$|no cli pager session$"
                self.assertEqual([c for c in router.sent if not re.match(allowed, c)], [])

    def test_names_models_and_link_state(self):
        for ident, host, model, port, state in (("ios_router", "LAB-ROUTER", "ISR4331/K9", "GigabitEthernet0/1", "disabled"), ("cisco_asa", "LAB-ASA", "ASA5506", "GigabitEthernet1/3", "disabled"), ("fortios", "LAB-FORTIGATE", "FortiGate-60F", "port2", "down"),
                                                ("routeros", "MikroTik", "hEX", "ether1", "up"), ("junos_routing", "LAB-SRX", "srx300", "ge-0/0/1", "down"), ("panos", "LAB-PA", "PA-440", "ethernet1/1", "up")):
            with self.subTest(ident):
                snapshot = self.open(Router(ident)).snapshot
                self.assertEqual((snapshot.hostname, snapshot.model, snapshot.interfaces[port]["status"]), (host, model, state))

    def test_changes_are_applied_and_verified_over_the_cable(self):
        for ident, port in (("ios_router", "GigabitEthernet0/1"), ("cisco_asa", "GigabitEthernet1/2"), ("fortios", "port2"), ("routeros", "ether2"), ("junos_routing", "ge-0/0/1")):
            with self.subTest(ident):
                service = self.open(Router(ident)).service
                intent = Intent(interfaces=[{"name": port, "address": "198.51.100.1/24"}],
                                routes=[{"id": "10", "destination": "203.0.113.0/24", "gateway": "198.51.100.2", "interface": port}])
                after, _ = service.apply(service.preview(intent))
                self.assertEqual(after.interfaces[port]["address"], "198.51.100.1/24")

    def test_fortigate_firewall_rule_is_verified_from_short_output(self):
        service = self.open(Router("fortios")).service
        rule = dict(id="100", source="192.0.2.0/24", destination="203.0.113.0/24", in_interface="port1", out_interface="port2", protocol="tcp", port="443", action="allow", nat="enable")
        after, _ = service.apply(service.preview(Intent(policies=[rule])))
        self.assertEqual(after.facts["firewall policy"]["100"]["action"], ["accept"])

    def test_fortigate_defaults_left_out_by_show_are_filled_in(self):
        driver = Demo("fortios").driver
        text = 'config system interface\n edit "port1"\n set type physical\n next\nend\nconfig firewall policy\n edit 1\n next\nend'
        facts = driver.parse(text, Demo("fortios").identity).facts
        self.assertEqual(facts["firewall policy"]["1"], {"status": ["enable"], "nat": ["disable"], "action": ["deny"]})

    def test_fortigate_refused_safety_check_stops(self):
        driver = Demo("fortios").driver
        def execute(command, required=True): return "Permission denied" if command == "show system settings" else ""
        with self.assertRaisesRegex(RuntimeError, "system settings"): driver.read_console(execute)

    def test_switches_stay_switches(self):
        for text in ("Cisco IOS Software\ncisco WS-C3750X-48 (PowerPC405) processor (revision A0) with 262144K bytes of memory.",
                     "Cisco IOS XE Software, Version 17.9.4\ncisco C9300-24P (X86) processor with 1331521K/6147K bytes of memory.",
                     "Cisco IOS Software\ncisco C1000-24T-4G-L (ARM) processor with 524288K bytes of memory."):
            self.assertIsNone(recognize("show version", text)); self.assertEqual(identify(text).id, "cisco_ios")
        self.assertIsNone(recognize("show version", "Model: ex2300-24t\nJunos: 21.4R3"))

    def test_routers_are_recognized(self):
        for model in ("ISR4331/K9 (1RU)", "CISCO2911/K9 (revision 1.0)", "C1111-8P (1RU)", "C891F-K9 (revision 1.0)", "2811 (revision 49.46)", "C8300-1N1S-6T (1RU)", "C921-4P (1RU)", "ASR1001-X (1NG)"):
            self.assertEqual(recognize("show version", f"Cisco IOS Software\ncisco {model} processor with 1K/2K bytes of memory."), "ios_router", model)

    def test_unlisted_cisco_without_switch_commands_is_a_router(self):
        router = Router("ios_router"); router.demo.identity = "Cisco IOS Software\ncisco NEW9 (rev 1) processor with 1K bytes of memory."
        self.assertEqual(self.open(router).snapshot.platform, "ios_router")

    def test_mikrotik_login_asks_for_plain_text(self):
        router = Router("routeros", ("MikroTik Login: ", "Password: ")); self.open(router)
        self.assertEqual(router.given, ["admin+ct511w4098h", "pw"])

    def test_password_change_is_left_to_the_user(self):
        for prompt in ("New Password:", "new password>", "Enter old password :"): self.assertEqual(console_state("x\n" + prompt)[0], "newpass")
        router = Router("fortios", ("FGT login: ", "Password: ", "New Password: "))
        with self.assertRaisesRegex(RuntimeError, "password changed"): self.open(router)
        self.assertEqual(router.given, ["admin", "pw"])

    def test_juniper_root_shell_enters_the_cli(self):
        class Root(Router):
            shell = True
            def __call__(self, data):
                line = data.decode().rstrip("\r")
                if self.shell and line != "cli": return b"\r\nroot@LAB-SRX:~ # "
                if self.shell: self.shell = False; return b"cli\r\n" + self.prompt.encode()
                return super().__call__(data)
        self.assertEqual(self.open(Root("junos_routing", ())).snapshot.hostname, "LAB-SRX")

    def test_unsupported_mode_is_explained(self):
        router = Router("fortios"); router.demo.identity = router.demo.identity.replace("configuration: disable", "configuration: multiple")
        with self.assertRaisesRegex(ValueError, "disabled VDOMs"): self.open(router)


class RouterWindowTests(test_auto_window.AutoWindowTests):
    def on_router(self): return self.window.provisioning.on_console and not self.window.busy and not self.window.provisioning.busy

    def plug_router(self, ident="ios_router"):
        self.respond = Router(ident, ()); self.ports = [test_auto_window.cable()]; self.until(self.on_router)

    def test_plugging_in_opens_the_router_workspace(self):
        self.plug_router(); pane = self.window.provisioning
        self.assertIs(self.window.tabs.currentWidget(), pane)
        self.assertEqual((pane.tiles.count(), pane.mode.currentText(), self.window.live_port), (3, "Console cable", "COM3"))
        self.assertTrue(self.window.switch_header.isVisible()); self.assertFalse(pane.connect_button.isEnabled())
        self.assertIn("LAB-ROUTER", self.text()); self.critical.assert_not_called()
        self.window.refresh(); self.until(self.on_router); self.assertIsNotNone(pane.snapshot)
        opened = len(self.opened); self.window.try_next(); self.assertEqual(len(self.opened), opened)

    def test_draft_returns_only_to_the_same_router(self):
        self.plug_router(); pane = self.window.provisioning
        pane.intent = Intent(interfaces=[{"name": "GigabitEthernet0/1", "address": "198.51.100.1/24"}])
        self.ports = []; self.until(lambda: not pane.on_console)
        self.assertEqual(pane.mode.currentText(), "SSH"); self.assertIsNone(pane.snapshot)
        self.plug_router(); self.assertTrue(pane.intent.interfaces)
        self.ports = []; self.until(lambda: not pane.on_console)
        self.plug_router("fortios"); self.assertFalse(pane.intent.interfaces)

    def test_disconnect_then_switch(self):
        self.plug_router(); self.window.disconnect_device()
        self.assertFalse(self.window.provisioning.on_console); self.assertFalse(self.console.is_open)
        self.respond = test_auto_window.Switch(); self.window.connect_device(); self.until(self.connected)


for _name in dir(test_auto_window.AutoWindowTests):
    if _name.startswith("test_") and _name not in RouterWindowTests.__dict__: setattr(RouterWindowTests, _name, None)

if __name__ == "__main__": unittest.main()

"""Stage, run, keep or undo; connection warnings; and first-time setup."""
import json
import re
import tempfile
import unittest
from unittest.mock import patch
from fake_console import FakeConsole
from switch_configurator.connected import attach
from switch_configurator.first_setup import Answers, looks_new
from switch_configurator.model import Address, ChangeSet, Neighbor
from switch_configurator.risks import carries_network, risks
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import DemoTransport, Login, SerialTransport, console_state
from switch_configurator.undo import possible, reverse
from switch_configurator.vendor_demo import demo_transport
from switch_configurator.vendors import DRIVERS

GI, TE = "GigabitEthernet1/0/", "TenGigabitEthernet1/1/"
PASSWORD = "Rack-side7!"


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    def open(self, ident="cisco_ios", transport=None):
        service = Service(transport or demo_transport(ident), self.store, driver_id=ident)
        return service, service.connect()

    def files(self): return "\n".join(p.read_text(encoding="utf-8") for p in (self.store.root / "backups").rglob("*") if p.is_file())


class SaveTests(Base):
    def test_every_switch_brand_saves_with_proof(self):
        for ident in DRIVERS:
            if ident == "juniper_junos": continue
            with self.subTest(ident):
                service, device = self.open(ident)
                self.assertEqual((service.save_startup(device) / "commands.txt").read_text(), service.driver.save_command)
                self.assertEqual(self.store.history()[0][2], "saved to startup")

    def test_silence_or_a_different_copy_is_not_proof(self):
        for ident in ("ruckus_fastiron", "hp_procurve", "dell_os10", "aruba_cx"):
            with self.subTest(ident):
                service, device = self.open(ident); real, driver = service.transport.command, service.driver
                with patch.object(service.transport, "command", side_effect=lambda c: "" if c == driver.save_command else real(c)):
                    with self.assertRaisesRegex(RuntimeError, "did not confirm"): service.save_startup(device)

    def test_a_failure_message_wins_over_a_progress_bar(self):
        service, device = self.open("cisco_nxos"); real = service.transport.command
        with patch.object(service.transport, "command", side_effect=lambda c: "[####] 100%\nConfiguration update aborted: request was aborted" if c.startswith("copy") else real(c)):
            with self.assertRaisesRegex(RuntimeError, "did not confirm"): service.save_startup(device)


class PromptTests(unittest.TestCase):
    def serial(self, respond, host="SW", style="hash"):
        transport = SerialTransport("COM3", timeout=2); transport.serial = FakeConsole(respond); transport.hostname, transport.prompt_style = host, style
        return transport

    def test_the_agreed_question_is_answered_once(self):
        for ident, host, style, prompt, asks, tail in (
                ("cisco_smb", "SW", "hash", "SW#", "Overwrite file [startup-config].... (Y/N)[N] ?", "done"),
                ("huawei_vrp", "SW", "angle", "<SW>", "The current configuration will be written to the device.\r\nAre you sure to continue?[Y/N]", "Save the configuration successfully."),
                ("extreme_exos", "SW", "exos", "* SW.4 #", "The configuration file primary.cfg already exists.\r\nDo you want to save configuration to primary.cfg and overwrite it? (y/N)", "Configuration saved to primary.cfg successfully.")):
            with self.subTest(ident):
                driver = DRIVERS[ident]()
                transport = self.serial(lambda data: (f"{data.decode()}\n{asks} " if data != b"y\r" else f"y\r\n{tail}\r\n{prompt}").encode(), host, style)
                self.assertIn(tail, transport.answer(driver.save_command, driver.save_question))
                self.assertEqual(transport.serial.written.count(b"y\r"), 1)

    def test_another_question_is_not_answered(self):
        transport = self.serial(lambda data: b"save\r\nErase everything? [Y/N] ")
        with self.assertRaises(TimeoutError): transport.answer("save", "(?i:overwrite file)[^\\n]*", limit=0.3)
        self.assertNotIn(b"y\r", transport.serial.written)

    def test_a_log_message_after_the_prompt_does_not_hang(self):
        transport = self.serial(lambda data: b"end\r\nSW#\r\n*Mar  1 00:05:01.123: %SYS-5-CONFIG_I: Configured from console by console\r\n")
        self.assertEqual(transport.command("end"), "")

    def test_a_long_name_is_shortened_while_configuring(self):
        name = "SW-SECOND-FLOOR-EAST-WING"
        transport = self.serial(lambda data: data + b"\n" + name[:20].encode() + b"(config-if)#", name)
        self.assertEqual(transport.command("shutdown"), "")
        with self.assertRaises(TimeoutError): self.serial(lambda data: data + b"\n" + name[:20].encode() + b"#", name).command("x", limit=0.2)


class UndoTests(Base):
    def change(self, service, changes): return service.apply(service.preview(changes))

    def test_undo_restores_ports_and_vlans(self):
        service, first = self.open()
        changes = ChangeSet({GI + "2": dict(mode="trunk", allowed_vlans="10,40", native_vlan=40, description="AP", enabled=False)}, {40: "GUEST", 10: "OFFICE"})
        after, path, _ = self.change(service, changes)
        back, notes = reverse(path, after)
        self.assertEqual((notes, back.removed, back.vlans), ([], [40], {10: "STAFF"}))
        restored, _, _ = self.change(service, back)
        self.assertEqual(restored.ports[GI + "2"].config, first.ports[GI + "2"].config); self.assertEqual(restored.vlans, first.vlans)

    def test_a_factory_port_returns_to_naming_no_mode(self):
        service, _ = self.open(transport=DemoTransport(new=True))
        after, path, _ = self.change(service, ChangeSet({GI + "1": dict(mode="access")}))
        back, _ = reverse(path, after)
        self.assertIn("no switchport mode", service.preview(back).commands)
        self.assertEqual(self.change(service, back)[0].ports[GI + "1"].config["mode"], "dynamic auto")

    def test_every_brand_can_undo_a_description_and_port_state(self):
        for ident in DRIVERS:
            with self.subTest(ident):
                service, device = self.open(ident)
                name = next(n for n, p in device.ports.items() if p.manageable and p.config["enabled"])
                after, path, _ = self.change(service, ChangeSet({name: dict(description="Changed", enabled=False)}))
                back, _ = reverse(path, after)
                self.assertEqual(self.change(service, back)[0].ports[name].config, device.ports[name].config)

    def test_later_changes_other_devices_and_old_records_are_respected(self):
        service, _ = self.open()
        _, path, _ = self.change(service, ChangeSet({GI + "2": dict(description="One", access_vlan=30)}))
        after, _, _ = self.change(service, ChangeSet({GI + "2": dict(description="Two")}))
        back, notes = reverse(path, after)
        self.assertEqual(back.ports, {GI + "2": dict(access_vlan=10)}); self.assertIn("changed again later", notes[0])
        after.hostname = "OTHER"
        with self.assertRaisesRegex(ValueError, "Connect to that device"): reverse(path, after)
        from pathlib import Path
        file = Path(path) / "intent.json"; data = json.loads(file.read_text()); del data["before"]; file.write_text(json.dumps(data))
        self.assertIn("before undo was added", possible(path))

    def test_a_vlan_in_use_stays(self):
        service, _ = self.open()
        _, path, _ = self.change(service, ChangeSet({}, {40: "GUEST"}))
        after, _, _ = self.change(service, ChangeSet({GI + "3": dict(access_vlan=40)}))
        with self.assertRaisesRegex(ValueError, "still used"): reverse(path, after)

    def test_unsaved_changes_are_remembered_until_written_to_memory(self):
        service, device = self.open()
        self.assertEqual(service.standing(device), ("", ""))
        after, path, _ = self.change(service, ChangeSet({GI + "2": dict(description="Trial")}))
        self.assertEqual(service.standing(after), ("trial", str(path)))
        self.assertEqual(service.standing(device), ("", ""), "after a reboot the old settings are back")
        service.save_startup(after); self.assertEqual(service.standing(after), ("kept", ""))


class RiskTests(Base):
    def test_who_carries_the_network(self):
        for platform, abilities, answer in (("cisco C9500-24Y4C", "Router Switch IGMP", True), ("Cisco IP Phone 8841", "Host Phone", False), ("", "B, R", True), ("", "B, W", False), ("", "B, T", False), ("", "", False)):
            self.assertEqual(carries_network(Neighbor("X", platform=platform, abilities=abilities)), answer, (platform, abilities))

    def test_ports_that_matter_are_named(self):
        service, device = self.open(); attach(device, service.read_connected(device).links)
        def said(patches, **more): return " ".join(risks(device, ChangeSet(patches), **more))
        self.assertIn("leads to DIST-01", said({TE + "1": dict(enabled=False)}))
        self.assertIn("trunk", said({TE + "2": dict(allowed_vlans="10")}))
        for quiet in ({TE + "1": dict(description="Core")}, {GI + "1": dict(enabled=False)}, {GI + "6": dict(access_vlan=30)}): self.assertEqual(said(quiet), "")
        device.ports[GI + "6"].addresses = [Address("00aa.bb00.1234")]
        self.assertIn("this computer", said({GI + "6": dict(enabled=False)}, own_macs=["00:AA:BB:00:12:34"]))
        self.assertIn("console cable is safer", said({GI + "7": dict(enabled=False)}, over_network=True))


class SetupTests(Base):
    def answers(self, **more): return Answers(**(dict(hostname="Home-SW1", username="floor", password=PASSWORD, address="192.168.1.2/24", gateway="192.168.1.1") | more))

    def test_a_new_switch_is_set_up_and_the_password_stays_out_of_every_file(self):
        service, device = self.open(transport=DemoTransport(new=True)); lines = []; service.log = lines.append
        self.assertTrue(looks_new(device))
        plan = service.plan_setup(self.answers())
        for command in ("hostname Home-SW1", "username floor privilege 15 secret (hidden)", "ip address 192.168.1.2 255.255.255.0", "ip default-gateway 192.168.1.1", "crypto key generate rsa general-keys modulus 2048", "line vty 5 15"): self.assertIn(command, plan.shown)
        self.assertNotIn(PASSWORD, repr(plan))
        after, _, _ = service.run_setup(plan)
        self.assertEqual(after.hostname, "Home-SW1"); self.assertFalse(looks_new(after)); self.assertEqual(service.transport.users, {"floor": PASSWORD})
        self.assertNotIn(PASSWORD, self.files() + "\n".join(lines)); self.assertEqual(service.secrets, ())

    def test_a_refused_password_is_not_shown_in_the_error(self):
        service, _ = self.open(transport=DemoTransport(new=True)); plan = service.plan_setup(self.answers()); real = service.transport.command
        with patch.object(service.transport, "command", side_effect=lambda c: "% Invalid: " + c if c.startswith("username") else real(c)):
            with self.assertRaises(RuntimeError) as caught: service.run_setup(plan)
        self.assertNotIn(PASSWORD, str(caught.exception) + self.files())

    def test_automatic_address_without_remote_login(self):
        service, _ = self.open(transport=DemoTransport(new=True)); service.transport.crypto = False
        with self.assertRaisesRegex(ValueError, "no SSH"): service.plan_setup(self.answers())
        plan = service.plan_setup(self.answers(address="", gateway="", remote=False))
        self.assertIn("ip address dhcp", plan.commands); self.assertFalse([c for c in plan.commands if "vty" in c or "crypto" in c]); service.run_setup(plan)

    def test_mistakes_are_explained_before_anything_is_sent(self):
        service, _ = self.open(transport=DemoTransport(new=True)); sent = []; real = service.transport.command
        with patch.object(service.transport, "command", side_effect=lambda c: sent.append(c) or real(c)):
            for wrong in (dict(hostname="my switch"), dict(password="short"), dict(password="has space 123"), dict(password="what?isit"), dict(address="192.168.1.0/24"), dict(address="192.168.1.2"),
                          dict(gateway="10.0.0.1"), dict(gateway="192.168.1.2"), dict(vlan=50), dict(username="a b"), dict(domain="x y"), dict(address="")):
                with self.subTest(wrong), self.assertRaises(ValueError): service.plan_setup(self.answers(**wrong))
        self.assertFalse([c for c in sent if not c.startswith("show")])

    def test_existing_login_rules_are_left_alone(self):
        service, _ = self.open(transport=DemoTransport(new=True)); real = service.transport.running
        with patch.object(service.transport, "running", side_effect=lambda: real().replace("version 17.9", "version 17.9\naaa new-model")):
            with self.assertRaisesRegex(ValueError, "login rules"): service.plan_setup(self.answers())


class NewDeviceTests(unittest.TestCase):
    """A switch without a configuration asks whether to run its own setup."""
    def console(self, last=b"\r\nSwitch>"):
        asked = [b"\r\nWould you like to enter the initial configuration dialog? [yes/no]: "]
        def respond(data):
            self.sent.append(data)
            if data == b"no\r": asked[0] = b"\r\nWould you like to terminate autoinstall? [yes]: " if last.endswith(b">") else last
            elif data == b"yes\r": asked[0] = last
            elif data == b"enable\r": asked[0] = b"\r\nSwitch#"
            return asked[0]
        return FakeConsole(respond)

    def connect(self, login, console):
        transport = SerialTransport("COM3", 9600, timeout=1, login=login); transport.boot_quiet = 0.05; transport.boot_retry = 0.3; transport.serial = console
        transport.connect(); return transport

    def setUp(self): self.sent = []

    def test_the_questions_are_skipped_only_after_a_yes(self):
        kinds = []
        def login(request): kinds.append(request.kind); return Login()
        self.assertEqual(self.connect(login, self.console()).hostname, "Switch")
        self.assertEqual(kinds, ["setup"]); self.assertIn(b"no\r", self.sent)

    def test_a_no_leaves_the_question_alone(self):
        with self.assertRaisesRegex(RuntimeError, "Raw console"): self.connect(lambda request: None, self.console())
        self.assertNotIn(b"no\r", self.sent)

    def test_a_demanded_enable_secret_goes_to_the_user(self):
        self.assertEqual(console_state("  Enter enable secret: ")[0], "newpass")
        with self.assertRaisesRegex(RuntimeError, "Raw console"): self.connect(lambda request: Login(), self.console(b"\r\n  Enter enable secret: "))


if __name__ == "__main__": unittest.main()

"""The health check and its fixes, on simulated switches."""
import os
import tempfile
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from switch_configurator.hardening import smart_install
from switch_configurator.health import check
from switch_configurator.health_ui import HealthDialog
from switch_configurator.model import ChangeSet, Neighbor
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import DemoTransport
from switch_configurator.undo import possible, reverse
from switch_configurator.vendor_demo import demo_transport

GI = "GigabitEthernet1/0/"


class HealthTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    def open(self, vstack=None, extra=""):
        self.demo = DemoTransport(); self.demo.vstack = vstack; real = self.demo.running
        self.demo.running = lambda: real().replace("\nend", "\n" + extra + "end")
        self.service = Service(self.demo, self.store); self.service.connect(); return self.service.discover_all()

    def found(self, device, **more): return {f.key: f for f in check(device, **more).findings}

    def test_switch_wide_fixes_are_sent_read_back_and_undone(self):
        device = self.open(vstack=True, extra="line con 0\n password hello123\n")
        found = {f.key: f for f in self.service.health(device).findings}
        system = found["vstack"].system | found["web"].system | found["plain"].system
        self.assertEqual(system, {"smart_install": True, "http": True, "password_encryption": True})
        plan = self.service.preview(ChangeSet(system=system))
        self.assertEqual(plan.commands, ["configure terminal", "no vstack", "no ip http server", "service password-encryption", "end"])
        after, path, _ = self.service.apply(plan)
        self.assertEqual((self.demo.vstack, self.demo.web, self.demo.scramble), (False, False, True)); self.assertEqual(possible(path), "")
        self.service.apply(self.service.preview(reverse(path, after)[0]))
        self.assertEqual((self.demo.vstack, self.demo.web, self.demo.scramble), (True, True, False))

    def test_a_setting_that_did_not_change_is_reported(self):
        device = self.open(vstack=True); real = self.demo.command
        self.demo.command = lambda text: "" if text == "no vstack" else real(text)
        with self.assertRaisesRegex(RuntimeError, "Smart Install: the switch still has"): self.service.apply(self.service.preview(ChangeSet(system={"smart_install": True})))

    def test_the_encrypted_web_page_is_offered_only_for_software_with_known_faults(self):
        device = self.open(extra="ip http secure-server\n"); self.assertEqual(self.found(device)["web"].system, {"http": True, "https": True})
        device.version = "15.0(2)SE6"; self.assertEqual(self.found(device)["web"].system, {"http": True})
        device.system["http"] = True; self.assertNotIn("web", self.found(device))

    def test_smart_install_answers(self):
        for text, refused, expected in (("Role: Client (SmartInstall enabled)", False, False), ("Role: Client (SmartInstall disabled)", False, True), ("Role: Client", False, True), ("Role: Director", False, None), ("% Invalid input", True, None)):
            self.assertIs(smart_install(text, refused), expected, text)

    def test_other_brands_refuse_switch_wide_settings(self):
        service = Service(demo_transport("arista_eos"), self.store, driver_id="arista_eos"); service.connect()
        with self.assertRaisesRegex(ValueError, "cannot be changed here"): service.preview(ChangeSet(system={"http": True}))

    def test_loop_protection_leaves_out_uplinks_and_respects_global_settings(self):
        device = self.open(); device.ports[GI + "3"].neighbors = [Neighbor("SW2", "Gi0/1", "cisco WS-C2960", "", "Switch IGMP")]
        fix = self.found(device)["edge"].fix
        self.assertNotIn(GI + "3", fix); self.assertFalse(any(n.startswith("Ten") for n in fix)); self.assertEqual(fix[GI + "1"], {"portfast": "enabled", "bpduguard": "enabled"})
        self.service.apply(self.service.preview(ChangeSet({n: p for n, p in fix.items()})))
        device.running += "\nspanning-tree portfast default\nspanning-tree portfast bpduguard default\n"
        self.assertNotIn("edge", self.found(device))

    def test_nothing_is_guessed_when_connected_devices_were_not_read(self):
        device = self.open()
        for p in device.ports.values(): p.neighbors, p.addresses = [], None
        report = check(device); self.assertNotIn("edge", [f.key for f in report.findings]); self.assertTrue(any("was not read" in s for s in report.skipped))

    def test_ports(self):
        device = self.open(); ports = device.ports
        ports[GI + "5"].config["access_vlan"] = 40
        ports[GI + "6"].config["mode"] = "dynamic auto"; ports[GI + "10"].config.update(mode="dynamic auto", description="")
        ports[GI + "7"].speed = "a-100"; ports[GI + "8"].metadata["live_duplex"] = "a-half"
        for n in ("21", "22"): ports[GI + n].neighbors = [Neighbor("SW9", "Gi0/" + n, "cisco WS-C2960", "", "Switch")]
        ports[GI + "21"].config["description"] = ""; ports[GI + "21"].neighbors[0].name = "SW9;reload\n!"
        ports[GI + "22"].neighbors[0].name = "SW9;reload\n!"
        found = self.found(device, trial=True)
        self.assertEqual(found["vlan"].vlans, {40: "VLAN0040"}); self.assertEqual(list(found["dynamic"].fix), [GI + "6"]); self.assertEqual(found["dynamic"].ports, [GI + "6", GI + "10"])
        ports[GI + "6"].status = "notconnect"; self.assertIn("Nothing is plugged in", self.found(device)["dynamic"].how)
        self.assertEqual((found["slow"].ports, found["half"].ports, found["parallel"].ports), ([GI + "7"], [GI + "8"], [GI + "21", GI + "22"]))
        self.assertEqual(found["names"].fix, {GI + "21": {"description": "To SW9reload"}})  # nothing a neighbor sends can become a command
        self.assertEqual((found["unused"].ports, found["unused"].chosen), ([GI + "10"], False)); self.assertIn("trial", found); self.assertIn("BPDU Guard", found["stopped"].why)

    def test_logins(self):
        for text, key, expected in (("snmp-server community public RO\n", "snmp", True), ("snmp-server community s3cret RO\n", "snmp", False), ("no spanning-tree vlan 10\n", "stp", True), ("ntp server 10.0.0.1\n", "clock", False),
                                    ("enable secret 5 x\n", "login", False), ("enable password 7 0822\n", "enable", True), ("enable password 7 0822\n", "plain", False), ("enable password open\n", "plain", True),
                                    ("line vty 5 15\n transport input telnet ssh\n", "telnet", True), ("line vty 5 15\n no login\n", "open", True), ("line vty 5 15\n no login\n transport input none\n", "open", False)):
            with self.subTest(text): self.assertEqual(key in self.found(self.open(extra=text)), expected)
        device = self.open(); device.running = device.running.replace("line vty 0 4", "line vty 0 4\n transport input ssh").replace("line vty 5 15", "line vty 5 15\n transport input ssh")
        self.assertNotIn("telnet", self.found(device))

    def test_every_offered_fix_is_accepted_by_its_driver(self):
        from switch_configurator.vendors import DRIVERS, get_driver
        for ident in DRIVERS:
            service = Service(demo_transport(ident), self.store, driver_id=ident); service.connect(); device = service.discover_all()
            for f in service.health(device).findings:
                if f.fixable: get_driver(ident).commands(ChangeSet(f.fix, f.vlans, system=f.system), device)


class HealthDialogTests(unittest.TestCase):
    def test_stage(self):
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            service = Service(DemoTransport(), Store(folder)); service.connect(); device = service.discover_all()
            waiting = ChangeSet({GI + "2": {"portfast": "disabled"}})
            dialog = HealthDialog(device, service.health(device), waiting)
            def select(key):
                index = next(i for i, f in enumerate(dialog.report.findings) if f.key == key)
                for i in range(dialog.list.topLevelItemCount()):
                    head = dialog.list.topLevelItem(i)
                    for j in range(head.childCount()):
                        if head.child(j).data(0, Qt.ItemDataRole.UserRole) == index: dialog.list.setCurrentItem(head.child(j))
            select("login"); self.assertTrue(dialog.stage.isHidden())
            select("edge"); dialog.stage.click(); self.assertFalse(dialog.error.isHidden()); self.assertEqual(dialog.changes.ports, waiting.ports)
            for i in range(dialog.ports.count()):
                if dialog.ports.item(i).data(Qt.ItemDataRole.UserRole) == GI + "2": dialog.ports.item(i).setCheckState(Qt.CheckState.Unchecked)
            dialog.stage.click(); self.assertEqual(dialog.changes.ports[GI + "1"], {"portfast": "enabled", "bpduguard": "enabled"}); self.assertFalse(dialog.stage.isEnabled())
            select("web"); dialog.stage.click(); self.assertEqual(dialog.changes.system, {"http": True}); self.assertEqual(waiting.system, {})


if __name__ == "__main__": unittest.main()

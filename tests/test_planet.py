import re
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from switch_configurator.connected import attach
from switch_configurator.console_probe import clean
from switch_configurator.library_demo import PlanetDemo
from switch_configurator.model import ChangeSet
from switch_configurator.panel_layout import layout
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.survey import guess
from switch_configurator.terminal import TerminalDialog
from switch_configurator.transport import Login, SerialTransport
from switch_configurator.vendors import get_driver, identify
from switch_configurator.vendors.library import spread
from fake_console import FakeConsole
from test_older_switches import Shell

UPLINK, DESK = "GigabitEthernet 1/21", "GigabitEthernet 1/3"
PAGER = "-- more --, next page: Space, continue: g, quit: ^C"
# From a real GS-5220-16S8C, with its name and addresses replaced.
VERSION = """
MAC Address      : 00-30-4f-00-00-01
System Contact   : 
System Name      : LAB-PLANET
System Time      : 1970-01-01 Thu 10:34:00-06:00

Active Image
------------
Image            :  (primary)
Version          : 1.366180531

Alternate Image
---------------
Version          : 1.342c160707

Product          : PLANETGS-5220-16S8C Managed Switch
Software Version : 1.366180531
Build Date       : 2018-05-31T10:42:51+08:00
"""
RUNNING = "\n".join(["Building configuration...", "hostname LAB-PLANET", "username admin privilege 15 password (hidden)", "!", "vlan 1", "!", "ip route 0.0.0.0 0.0.0.0 192.0.2.1", "ntp",
                     "spanning-tree mst name 00-30-4f-00-00-01 revision 0", "voice vlan oui 00-30-4F description Planet phones ", "!"]
                    + [line for n in range(1, 25) for line in [f"interface GigabitEthernet 1/{n}", " lldp cdp-aware  "] + ([" media-type rj45"] if n < 9 else []) + ([" description UPLINK"] if n == 1 else []) + ["!"]]
                    + ["interface vlan 1", " ip address 192.0.2.4 255.255.255.0", "!", "spanning-tree aggregation", " spanning-tree link-type point-to-point", "!", "line console 0", "!", "end"])
VLANS = "VLAN  Name                              Interfaces\n----  --------------------------------  ----------\n1     default                           Gi 1/1-24\n"


def rub(text, back="\b"): return back * len(text) + " " * len(text) + back * len(text)
def turn(): return rub(PAGER, "\x1b[D")  # the page marker is rubbed out by stepping left


class Retyping(Shell):
    """Rubs out and retypes what was sent, as the real switch does, and pages until told not to."""
    paging, waiting = True, ""

    def __call__(self, data):
        if data == b" " and self.waiting: rest, self.waiting = self.waiting, ""; return (turn() + rest).encode()
        if self.login or data == b"\r": return super().__call__(data)
        command = data.decode().rstrip("\r")
        body = super().__call__(data).decode().partition("\r\n")[2].replace("\r\n", "\n").replace("\n", "\r\n")
        if command == "terminal length 0": self.paging = False
        lines = body.split("\r\n")
        if self.paging and len(lines) > 12: body, self.waiting = "\r\n".join(lines[:10]) + "\r\n" + PAGER, "\r\n".join(lines[10:])
        return (command[:3] + rub(command[:3]) + command[:7] + rub(command[:7]) + command + "\r\n" + body).encode()


class PlanetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    def connect(self, demo=None):
        service = Service(demo or PlanetDemo(), self.store)
        return service, service.connect()

    def test_backspaces_are_carried_out(self):
        self.assertEqual(clean("sho" + rub("sho") + "show ve" + rub("show ve") + "show version\r\n"), "show version\n")
        self.assertEqual(clean("one\r\n" + PAGER + turn() + "two"), "one\ntwo")
        self.assertEqual(clean("line\r\n" + "\b" * 9 + "next"), "line\nnext")

    def test_the_real_capture_is_understood(self):
        driver = get_driver("planet_gs5220")
        self.assertEqual(identify(VERSION, "show version").id, "planet_gs5220")
        status = PlanetDemo().show("show interface * status")
        device = driver.parse({"show version": VERSION, "show running-config": RUNNING, "show vlan": VLANS, "show interface * status": status})
        self.assertEqual((device.hostname, device.model, device.version, len(device.ports), device.vlans), ("LAB-PLANET", "GS-5220-16S8C", "1.366180531", 24, {1: "default"}))
        port = device.ports["GigabitEthernet 1/1"]
        self.assertEqual((port.config["description"], port.config["mode"], port.config["access_vlan"], port.status, port.speed), ("UPLINK", "access", 1, "connected", "1Gfdx"))
        self.assertTrue(all(p.manageable for p in device.ports.values()))
        self.assertTrue(driver.is_error("                   ^\n% Invalid word detected at '^' marker."))
        self.assertFalse(driver.is_error("% Saving 1833 bytes to flash:startup-config"))

    def test_the_real_status_table(self):
        row = "GigabitEthernet 1/{}     enabled  Auto            disabled      10056      Discard    {}       "
        pattern = get_driver("planet_gs5220").rules["status_row"]
        self.assertEqual([re.match(pattern, row.format(9, link))["status"] for link in ("Down", "1Gfdx", "100Mhdx", "Up")], ["Down", "1Gfdx", "100Mhdx", "Up"])
        self.assertIsNone(re.match(pattern, row.format(9, "Loop")))
        text = "".join(row.format(n, "Down") + "\r\n" + PAGER + turn() for n in range(1, 25))
        self.assertEqual(len([line for line in clean(text).splitlines() if re.match(pattern, line)]), 24)

    def test_the_live_terminal_rubs_out_the_page_marker(self):
        app = QApplication.instance() or QApplication([])
        with patch("switch_configurator.terminal.ConsoleWorker.start"): dialog = TerminalDialog("COM9", 115200)
        for character in "one\r\n" + PAGER + turn() + "two\r\nsho" + rub("sho") + "show vlan": dialog.append(character)  # one at a time, so every code is split
        self.assertEqual(dialog.output.toPlainText(), "one\ntwo\nshow vlan"); dialog.close(); app.processEvents()

    def test_other_brands_and_models_are_not_claimed(self):
        self.assertIsNone(identify(VERSION.replace("PLANETGS-5220-16S8C", "PLANETWGSW-24040"), "show version"))
        self.assertEqual(guess(VERSION), "Planet switch")

    def test_over_the_console(self):
        demo = PlanetDemo(); console = Retyping(demo, "LAB-PLANET#", [("Username:", "admin"), ("Password:", "pw")])
        with patch("serial.Serial", return_value=FakeConsole(console, 115200)):
            service = Service(SerialTransport("COM9", None, timeout=2, login=lambda request: Login("admin", "pw")), self.store); device = service.connect()
        self.assertEqual((device.driver_id, len(device.ports)), ("planet_gs5220", 24))
        self.assertNotIn("\b", device.running); self.assertNotIn("more --", device.running); self.assertNotIn("show run", device.running)
        service.apply(service.preview(ChangeSet(ports={DESK: {"description": "Printer"}})))
        self.assertEqual(demo.ports[DESK]["description"], "Printer")

    def test_neighbors_and_addresses(self):
        service, device = self.connect(); attach(device, service.read_connected(device).links)
        self.assertEqual([(n.name, n.address) for n in device.ports["GigabitEthernet 1/2"].neighbors][0][0], "AP-LOBBY")
        self.assertEqual([(a.mac, a.vlan) for a in device.ports["GigabitEthernet 1/1"].addresses], [("00:aa:bb:00:00:01", "10")])
        self.assertEqual(len(device.ports[UPLINK].addresses), 1)

    def test_changes(self):
        service, device = self.connect()
        self.assertFalse(device.ports["GigabitEthernet 1/24"].manageable)
        preview = service.preview(ChangeSet(vlans={40: "CAMERAS"}, ports={DESK: {"access_vlan": 40, "description": "Door", "speed": "100", "duplex": "full", "portfast": "enabled", "bpduguard": "enabled"}}))
        self.assertEqual(preview.commands, ["configure terminal", "vlan 40", "name CAMERAS", "exit", "interface " + DESK, "description Door", "switchport access vlan 40",
                                            "speed 100", "duplex full", "spanning-tree bpdu-guard", "spanning-tree edge", "exit", "end"])
        service.apply(preview)
        self.assertEqual((service.transport.ports[DESK]["untagged"], service.transport.vlans[40]), (40, "CAMERAS"))

    def test_trunks(self):
        service, device = self.connect()
        self.assertEqual(device.ports[UPLINK].config["allowed_vlans"], "1,10,20")
        preview = service.preview(ChangeSet(ports={UPLINK: {"allowed_vlans": "1,10"}, DESK: {"mode": "trunk", "native_vlan": 10, "allowed_vlans": "10,20"}}))
        self.assertIn("switchport trunk allowed vlan remove 20", preview.commands)
        self.assertIn("switchport trunk allowed vlan remove 1-9,11-19,21-4094", preview.commands)
        service.apply(preview)
        self.assertEqual((service.transport.ports[DESK]["mode"], service.transport.ports[DESK]["allowed"]), ("trunk", {10, 20}))

    def test_vlan_4095_is_left_out(self):
        self.assertEqual((spread("10,20,4095"), spread("4095"), max(spread("1-9,11-4095"))), ({10, 20}, set(), 4094))

    def test_write_to_memory(self):
        service, device = self.connect(); service.save_startup(device)
        self.assertIn("copy running-config startup-config", service.transport.sent)
        self.assertEqual(service.transport.saved, service.transport.running())

    def test_panel(self):
        names = [f"GigabitEthernet 1/{n}" for n in range(1, 25)] + [f"10GigabitEthernet 1/{n}" for n in (1, 2)]
        groups = layout(names, "planet_gs5220")[0].groups
        self.assertEqual([len(g.cells) for g in groups], [24, 2]); self.assertEqual(groups[0].title, "Gi 1/1–24")


if __name__ == "__main__": unittest.main()

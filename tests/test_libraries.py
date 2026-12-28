import copy
import json
import re
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch
from switch_configurator import vendors
from switch_configurator.vendors import library as lib
from switch_configurator.connected import attach
from switch_configurator.library_demo import ComwareDemo, PowerDemo, WirelessDemo
from switch_configurator.model import ChangeSet
from switch_configurator.panel_layout import layout
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import Login, SerialTransport, console_state
from fake_console import FakeConsole

GE = "GigabitEthernet1/0/"


class Prompted:
    """A simulator behind a serial console, with its real prompt and optional login."""
    def __init__(self, demo, prompt, login=(), echo=True):
        self.demo, self.prompt, self.login, self.asked = demo, prompt, list(login), []

    def __call__(self, data):
        line = data.decode().rstrip("\r")
        if self.login:
            question, answer = self.login[0]
            if line:
                self.asked.append(line)
                if line == answer: self.login.pop(0)
            if self.login: return ("\r\n" + self.login[0][0]).encode()
            return ("\r\nWelcome\r\n" + self.where()).encode()
        output = self.demo.command(line) if line else ""
        return f"{line}\r\n{output}\r\n{self.where()}".encode()

    def where(self):
        context = getattr(self.demo, "context", None)
        if context is None: return self.prompt
        return f"[{self.demo.host}]" if context == "system" else f"[{self.demo.host}-{'vlan' if isinstance(context, int) else ''}{context}]"


class LibraryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name); self.store = Store(folder.name)

    def serial(self, console, login=None):
        transport = SerialTransport("COM9", None, timeout=2, login=login)
        with patch("serial.Serial", return_value=FakeConsole(console)): device = Service(transport, self.store).connect()
        return transport, device

    def connect(self, demo):
        service = Service(demo, self.store)
        return service, service.connect()

    # Reading
    def test_comware_reads_ports_vlans_and_neighbors(self):
        service, device = self.connect(ComwareDemo())
        self.assertEqual((device.driver_id, device.hostname, device.model, device.version, len(device.ports)), ("hpe_comware", "LAB-5130", "HPE 5130-24G-4SFP+ EI", "7.1.070", 28))
        self.assertEqual([device.ports[n].status for n in (GE + "1", GE + "3")], ["connected", "notconnect"])
        uplink = device.ports["Ten-GigabitEthernet1/0/25"].config
        self.assertEqual((uplink["mode"], uplink["allowed_vlans"]), ("trunk", "1,10,20"))
        attach(device, service.read_connected(device).links)
        self.assertEqual((device.ports[GE + "2"].neighbors[0].name, device.ports[GE + "1"].addresses[0].mac), ("DIST-01", "00aa-bb00-0001"))
        self.assertEqual([len(g.cells) for m in layout(list(device.ports), device.driver_id) for g in m.groups], [24, 4])

    def test_comware_published_status_layouts(self):
        rule = tomllib.loads((lib.FOLDER / "hpe_comware.toml").read_text())["switch"]["status_row"]
        for line, expected in (("GE0/1                DOWN auto    A      A    1", ("GE0/1", "DOWN", "auto")),
                               ("GE3/0                UP   1G(a)     F(a)   A    1", ("GE3/0", "UP", "1G(a)")),
                               ("BAGG10               UP   20G(a)  F(a)   T    4094 mydescr", ("BAGG10", "UP", "20G(a)"))):
            self.assertEqual(re.match(rule, line).group("port", "status", "speed"), expected)
        for line in ("GE0/0                ADM  DOWN     --              ### NOT USED ###", "Vlan1                UP   UP       9.10.11.12   ### LAN ###"):
            self.assertIsNone(re.match(rule, line))

    def test_comware_ports_it_cannot_model_are_read_only(self):
        demo = ComwareDemo(); original = demo.running
        demo.running = lambda: original().replace("interface GigabitEthernet1/0/5\n port link-mode bridge", "interface GigabitEthernet1/0/5\n port link-mode bridge\n port link-type hybrid").replace(
            "interface GigabitEthernet1/0/6\n port link-mode bridge", "interface GigabitEthernet1/0/6\n port link-mode bridge\n port link-aggregation group 1")
        _, device = self.connect(demo)
        self.assertEqual([device.ports[GE + n].manageable for n in "456"], [True, False, False])

    def test_wireless_controller_published_layouts(self):
        rows = {t.title: t.row for t in vendors.EQUIPMENT["cisco_aireos"].data["tables"]}
        ap = re.match(rows["Access points"], "2800-Default                    3      AIR-AP2802I-E-K9       c0:ff:ee:c0:ff:ee  default location      IT          172.25.81.216    0        [0 ,0 ,0 ]")
        self.assertEqual(ap.group("name", "model", "location"), ("2800-Default", "AIR-AP2802I-E-K9", "default location"))
        wlan = re.match(rows["Wireless networks"], "17       Test_lab / Test_lab                                                      Enabled   office_wireless       none        ")
        self.assertEqual(wlan.group("id", "name", "status", "interface"), ("17", "Test_lab / Test_lab", "Enabled", "office_wireless"))
        for line, expected in (("1  Normal  Forw Enable  Auto       1000 Full  Up     Enable  N/A     ", ("1", "1000 Full", "Up")), ("4  Normal  Disa Disable Auto       Auto       Down   Enable  Enable  (Power Off) ", ("4", "Auto", "Down"))):
            self.assertEqual(re.match(rows["Ports"], line).group("port", "speed", "link"), expected)

    def test_power_strip_documented_layouts(self):
        rows = {t.title: t.row for t in vendors.EQUIPMENT["apc_rpdu"].data["tables"]}
        self.assertEqual(re.match(rows["Outlets"], "3: BobbysServer: On").group("number", "name", "state"), ("3", "BobbysServer", "On"))
        self.assertEqual(re.match(rows["Outlets"], " 5: Outlet 5: Off*").group("number", "name", "state", "note"), ("5", "Outlet 5", "Off", "*"))
        self.assertIsNone(re.match(rows["Outlets"], "E000: Success"))
        self.assertEqual(re.match(rows["Load by phase"], "3: 4 A").group("phase", "load"), ("3", "4 A"))

    def test_metered_power_strip_without_outlet_control_still_connects(self):
        demo = PowerDemo(); command = demo.command
        demo.command = lambda text: "E101: Command Not Found" if text.startswith("ol") else command(text)
        _, device = self.connect(demo)
        self.assertEqual((device.tables["Outlets"], len(device.tables["Load by phase"])), ([], 1))
        self.assertIn("Not available on this device: olStatus all", device.warnings)

    # Connecting over serial
    def test_each_prompt_style_connects_by_itself(self):
        for demo, prompt, ident in ((ComwareDemo(), "<LAB-5130>", "hpe_comware"), (WirelessDemo(), "(Cisco Controller) >", "cisco_aireos"), (PowerDemo(), "apc>", "apc_rpdu"), (PowerDemo(), "APC>", "apc_rpdu")):
            with self.subTest(prompt):
                transport, device = self.serial(Prompted(demo, prompt))
                self.assertEqual(device.driver_id, ident)
                self.assertTrue(transport.alive())
                self.assertFalse([c for c in demo.sent if not lib.read_only(c) and not lib.PAGING.fullmatch(c)])

    def test_logins_in_each_brands_wording(self):
        for demo, prompt, asks, ident in ((PowerDemo(), "apc>", ("User Name : ", "Password  : "), "apc_rpdu"), (WirelessDemo(), "(Cisco Controller) >", ("User: ", "Password:"), "cisco_aireos"),
                                          (ComwareDemo(), "<LAB-5130>", ("login: ", "Password: "), "hpe_comware")):
            with self.subTest(ident):
                console = Prompted(demo, prompt, [(asks[0], "admin"), (asks[1], "pw")])
                _, device = self.serial(console, lambda request: Login("admin", "pw"))
                self.assertEqual((device.driver_id, console.asked), (ident, ["admin", "pw"]))

    def test_a_cisco_switch_prompt_is_still_user_mode(self):
        self.assertEqual(console_state("SW-APC>"), ("user", "SW-APC"))
        self.assertEqual(console_state("apc>"), ("apc", "apc"))

    def test_comware_changes_over_a_serial_console(self):
        demo = ComwareDemo(); transport = SerialTransport("COM9", 9600, timeout=2)
        with patch("serial.Serial", return_value=FakeConsole(Prompted(demo, "<LAB-5130>"))):
            service = Service(transport, self.store); service.connect()
        after, _, _ = service.apply(service.preview(ChangeSet({GE + "3": {"description": "Camera", "access_vlan": 40}}, {40: "CAMERAS"})))
        self.assertEqual((after.ports[GE + "3"].config["access_vlan"], after.vlans[40], demo.context), (40, "CAMERAS", None))

    # Changing
    def test_comware_uses_its_own_commands(self):
        service, device = self.connect(ComwareDemo())
        plan = service.preview(ChangeSet({GE + "4": {"mode": "trunk", "native_vlan": 1, "allowed_vlans": "10,20"}, GE + "1": {"enabled": False, "description": ""}}))
        self.assertEqual(plan.commands, ["system-view", "interface " + GE + "4", "port link-type trunk", "port trunk pvid vlan 1", "undo port trunk permit vlan all", "port trunk permit vlan 10 20", "quit",
                                         "interface " + GE + "1", "shutdown", "undo description", "quit", "return"])
        after, _, _ = service.apply(plan)
        self.assertEqual((after.ports[GE + "4"].config["allowed_vlans"], after.ports[GE + "1"].status), ("10,20", "disabled"))

    def test_long_vlan_lists_are_split(self):
        self.assertEqual(lib.vlan_words("all"), ["all"])
        self.assertEqual(lib.vlan_words("none"), [])
        self.assertEqual([len(p.split()) for p in lib.vlan_words(",".join(str(n) for n in range(1, 25, 2)))], [10, 2])
        self.assertEqual(lib.spread("1 10 to 12"), {1, 10, 11, 12})

    def test_equipment_actions_send_and_confirm(self):
        for demo, action, keys, value, table, column, expected in ((WirelessDemo(), "wlan_off", ["2"], "", "Wireless networks", "status", "Disabled"),
                                                                  (WirelessDemo(), "ap_rename", ["AP-LOBBY"], "AP-FRONT", "Access points", "name", "AP-FRONT"),
                                                                  (PowerDemo(), "outlet_off", ["3", "4"], "", "Outlets", "state", "Off")):
            with self.subTest(action):
                service, device = self.connect(demo)
                plan = service.driver.plan(device, action, keys, value)
                after = service.act(plan)
                self.assertIn(expected, [row[column] for row in after.tables[table]])
                self.assertEqual(self.store.history()[0][2], "verified")
        intent = json.loads((Path(self.store.history()[0][3]) / "intent.json").read_text())
        self.assertIn("ports", intent)

    def test_restart_is_not_reported_as_proven(self):
        service, device = self.connect(PowerDemo())
        service.act(service.driver.plan(device, "outlet_restart", ["1"]))
        self.assertEqual(self.store.history()[0][2], "sent; not verified")

    def test_action_that_does_not_take_effect_is_a_failure(self):
        demo = PowerDemo(); service, device = self.connect(demo); command = demo.command
        demo.command = lambda text: "E000: Success" if text.startswith("olOff") else command(text)
        with self.assertRaisesRegex(RuntimeError, "does not show the change"): service.act(service.driver.plan(device, "outlet_off", ["1"]))

    def test_nothing_is_sent_when_the_outlet_changed_since_review(self):
        demo = PowerDemo(); service, device = self.connect(demo); plan = service.driver.plan(device, "outlet_off", ["1"])
        demo.outlets["1"][1] = "Off"; demo.sent.clear()
        with self.assertRaisesRegex(RuntimeError, "Nothing was sent"): service.act(plan)
        self.assertNotIn("olOff 1", demo.sent)

    def test_client_counts_moving_does_not_block_a_rename(self):
        demo = WirelessDemo(); service, device = self.connect(demo); command = demo.command
        plan = service.driver.plan(device, "ap_rename", ["AP-OFFICE"], "AP-DESK")
        demo.command = lambda text: re.sub(r"\d+$", "99", command(text), flags=re.M) if text == "show ap summary" else command(text)
        self.assertIn("AP-DESK", [r["name"] for r in service.act(plan).tables["Access points"]])

    def test_names_that_are_not_plain_never_reach_a_command(self):
        service, device = self.connect(WirelessDemo())
        with self.assertRaises(ValueError): service.driver.plan(device, "ap_rename", ["AP-LOBBY"], "X Y")
        with self.assertRaises(ValueError): service.driver.plan(device, "ap_rename", ["AP-LOBBY"], "")
        device.tables["Access points"][0]["name"] = "bad;name"
        with self.assertRaisesRegex(ValueError, "safely"): service.driver.plan(device, "ap_rename", ["bad;name"], "OK")

    # Library files
    def test_unsafe_or_broken_libraries_are_refused(self):
        good = tomllib.loads((lib.FOLDER / "apc_rpdu.toml").read_text())
        def broken(change):
            data = copy.deepcopy(good); change(data)
            with self.assertRaises(lib.LibraryError): lib.build(data)
        lib.build(copy.deepcopy(good))
        broken(lambda d: d["tables"][0].update(command="olOff all"))
        broken(lambda d: d["tables"][0].update(command="show run | redirect flash:x"))
        broken(lambda d: d.update(setup=["reload"]))
        broken(lambda d: d.update(identify="reboot"))
        broken(lambda d: d["tables"][0].update(row="("))
        broken(lambda d: d["tables"][0].update(key="missing"))
        broken(lambda d: d["actions"][0].update(commands=["olOn {nothing}"]))
        broken(lambda d: d["actions"][0].update(commands=["olOn {number}\nreboot"]))
        broken(lambda d: d["actions"][0].update(table="Missing"))
        broken(lambda d: d.pop("fingerprint"))

    def test_user_folder_adds_a_brand_and_reports_bad_files(self):
        folder = self.folder / "libraries"; folder.mkdir()
        text = (lib.FOLDER / "apc_rpdu.toml").read_text(encoding="utf-8")
        (folder / "mine.toml").write_text(text.replace('id = "apc_rpdu"', 'id = "my_strip"').replace("RPDU ID:", "MY STRIP:"), encoding="utf-8")
        (folder / "copy.toml").write_text(text, encoding="utf-8")
        (folder / "broken.toml").write_text("id = ", encoding="utf-8")
        with patch.dict(vendors.EQUIPMENT):
            problems = vendors.load_libraries(folder)
            self.assertIn("my_strip", vendors.EQUIPMENT)
            self.assertEqual([p.split(":")[0] for p in problems], ["broken.toml", "copy.toml"])
            demo = PowerDemo(); command = demo.command; demo.command = lambda text: command(text).replace("RPDU ID:", "MY STRIP:")
            self.assertEqual(self.connect(demo)[1].driver_id, "my_strip")
        self.assertEqual(vendors.load_libraries(self.folder / "absent"), [])


if __name__ == "__main__": unittest.main()

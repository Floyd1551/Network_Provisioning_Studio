import re
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from switch_configurator.connected import attach
from switch_configurator.console_probe import clean, detect_baud
from switch_configurator.library_demo import DEMOS, FastIronDemo, SmallBusinessDemo
from switch_configurator.model import ChangeSet
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import Login, SerialTransport, console_state
from switch_configurator.vendors import library as lib
from fake_console import FakeConsole
from test_libraries import Prompted

FIRST = {"hp_procurve": "3", "ruckus_fastiron": "1/1/3", "huawei_vrp": "GigabitEthernet0/0/3", "cisco_smb": "gi3"}
UPLINK = {"hp_procurve": "25", "ruckus_fastiron": "1/2/1", "huawei_vrp": "XGigabitEthernet0/0/1", "cisco_smb": "gi25"}
GROUPED = {"hp_procurve": "28", "ruckus_fastiron": "1/2/4", "huawei_vrp": "XGigabitEthernet0/0/4", "cisco_smb": "gi28"}


class Shell(Prompted):
    """A console whose prompt shows the context, as each brand writes it."""
    def where(self):
        context, host = self.demo.context, self.demo.host
        if self.demo.prompt_style == "angle": return f"<{host}>" if context is None else f"[~{host}]" if context == "config" else f"[{host}-{context[1]}]"
        if context is None: return self.prompt
        if context == "config": return self.prompt[:-1].rstrip() + "(config)#"
        name = {"port": "eth-", "vlan": "vlan-"}.get(context[0], "config-") if self.demo.host == "LAB-2530" else "config-if-"
        return self.prompt[:-1].rstrip() + f"({name}{context[1]})#"


class OlderSwitchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    def connect(self, ident, demo=None):
        service = Service(demo or DEMOS[ident](), self.store)
        return service, service.connect()

    def rules(self, ident): return tomllib.loads((lib.FOLDER / f"{ident}.toml").read_text(encoding="utf-8"))

    def test_discovery(self):
        for ident, model in (("hp_procurve", "J9776A"), ("ruckus_fastiron", "ICX7150-24-POE"), ("huawei_vrp", "S5720-28X-LI-AC"), ("cisco_smb", "SG350-28 28-Port Gigabit Managed Switch")):
            with self.subTest(ident):
                service, device = self.connect(ident)
                self.assertEqual((device.driver_id, device.model, len(device.ports), device.vlans[10]), (ident, model, 28, "STAFF"))
                port, uplink = device.ports[FIRST[ident]], device.ports[UPLINK[ident]]
                self.assertEqual((port.config["mode"], port.config["access_vlan"], port.status), ("access", 10, "notconnect"))
                self.assertEqual((uplink.config["mode"], uplink.status), ("trunk", "connected"))
                self.assertFalse(device.ports[GROUPED[ident]].manageable)
                found = service.read_connected(device); attach(device, found.links)
                self.assertEqual(sum(bool(p.addresses) for p in device.ports.values()) > 0, True)
                self.assertIn("1", [p.addresses[0].vlan[0] for p in device.ports.values() if p.addresses])
                self.assertTrue(any(p.neighbors for p in device.ports.values()))
                self.assertFalse([c for c in service.transport.sent if not lib.read_only(c) and not lib.PAGING.fullmatch(c)])

    def test_access_port_edit_everywhere(self):
        for ident, name in FIRST.items():
            with self.subTest(ident):
                service, _ = self.connect(ident)
                after, _, _ = service.apply(service.preview(ChangeSet({name: {"description": "Lobby camera", "mode": "access", "access_vlan": 40, "enabled": False}}, {40: "CAMERAS"})))
                config = after.ports[name].config
                self.assertEqual((config["description"], config["access_vlan"], after.ports[name].status, after.vlans[40]), ("Lobby camera", 40, "disabled", "CAMERAS"))
                after, _, _ = service.apply(service.preview(ChangeSet({name: {"description": "", "enabled": True, "access_vlan": 10}})))
                self.assertEqual((after.ports[name].config["description"], after.ports[name].status, after.ports[name].config["access_vlan"]), ("", "notconnect", 10))

    def test_edits_over_a_serial_console(self):
        for ident, name in FIRST.items():
            with self.subTest(ident):
                demo = DEMOS[ident](); transport = SerialTransport("COM9", 9600, timeout=2)
                with patch("serial.Serial", return_value=FakeConsole(Shell(demo, f"{demo.host}#"))):
                    service = Service(transport, self.store); device = service.connect()
                self.assertEqual(device.driver_id, ident)
                after, _, _ = service.apply(service.preview(ChangeSet({name: {"access_vlan": 40}}, {40: "CAMERAS"})))
                self.assertEqual((after.ports[name].config["access_vlan"], demo.context), (40, None))

    def test_procurve_joins_ports_to_vlans(self):
        service, _ = self.connect("hp_procurve")
        plan = service.preview(ChangeSet({"3": {"mode": "trunk", "native_vlan": 1, "allowed_vlans": "10,20"}, "25": {"mode": "access", "access_vlan": 10}}))
        self.assertEqual(plan.commands, ["configure terminal", "vlan 1", "untagged 3", "exit", "vlan 10", "tagged 3", "exit", "vlan 20", "tagged 3", "exit",
                                         "vlan 10", "untagged 25", "exit", "vlan 20", "no tagged 25", "exit", "end"])
        after, _, _ = service.apply(plan)
        self.assertEqual([(after.ports[n].config["mode"], after.ports[n].config["native_vlan"], after.ports[n].config["allowed_vlans"]) for n in ("3", "25")], [("trunk", 1, "10,20"), ("access", 10, "none")])

    def test_procurve_refuses_unclear_trunks(self):
        service, device = self.connect("hp_procurve")
        for allowed, message in (("all", "List the tagged"), ("1,10", "leave out the native"), ("10,99", "Create every")):
            with self.assertRaisesRegex(ValueError, message): service.preview(ChangeSet({"3": {"mode": "trunk", "native_vlan": 1, "allowed_vlans": allowed}}))
        self.assertEqual((device.ports["28"].config["mode"], device.ports["28"].config["allowed_vlans"]), ("trunk", "10,20"))

    def test_fastiron_returns_a_port_to_the_default_vlan_first(self):
        service, _ = self.connect("ruckus_fastiron")
        self.assertEqual(service.preview(ChangeSet({"1/1/3": {"access_vlan": 20}})).commands, ["configure terminal", "vlan 10", "no untagged ethernet 1/1/3", "exit", "vlan 20", "untagged ethernet 1/1/3", "exit", "end"])
        self.assertEqual(service.preview(ChangeSet({"1/1/3": {"access_vlan": 1}})).commands, ["configure terminal", "vlan 10", "no untagged ethernet 1/1/3", "exit", "end"])

    def test_huawei_resets_a_port_before_changing_its_type(self):
        service, _ = self.connect("huawei_vrp"); a, b = "GigabitEthernet0/0/3", "XGigabitEthernet0/0/1"
        after, _, _ = service.apply(service.preview(ChangeSet({a: {"mode": "trunk", "native_vlan": 1, "allowed_vlans": "10,20"}, b: {"mode": "access", "access_vlan": 20}})))
        self.assertEqual((after.ports[a].config["allowed_vlans"], after.ports[b].config["mode"], after.ports[b].config["access_vlan"]), ("10,20", "access", 20))

    def test_trunks_are_view_only_where_commands_depend_on_the_version(self):
        for ident, demo, release in (("ruckus_fastiron", FastIronDemo, "08.0.30uT313"), ("cisco_smb", SmallBusinessDemo, "0.9")):
            old = type("Old", (demo,), {"release": release})()
            service = Service(old, self.store); device = service.connect()
            self.assertFalse(device.trunk_edits)
            self.assertFalse(device.ports[UPLINK[ident]].manageable)
            with self.assertRaisesRegex(ValueError, "cannot be edited yet"): service.preview(ChangeSet({FIRST[ident]: {"mode": "trunk", "native_vlan": 1, "allowed_vlans": "10"}}))

    def test_unset_port_mode_is_not_guessed(self):
        for ident, name in (("huawei_vrp", "GigabitEthernet0/0/24"), ("cisco_smb", "gi24")):
            service, device = self.connect(ident)
            self.assertEqual(device.ports[name].config["mode"], "dynamic auto")
            with self.assertRaisesRegex(ValueError, "explicitly"): service.preview(ChangeSet({name: {"access_vlan": 10}}))

    def test_published_layouts(self):
        for ident, lines in {"hp_procurve": {"  1     10/100TX   | No        Yes     Up     100FDx     MDIX off": ("1", "Up", "100FDx"), "  8                       | No        Yes     Down                   off  0": ("8", "Down", None),
                                             "  A1    100/1000T  | No        No      Down   1000FDx    Auto off  0": ("A1", "Down", "1000FDx")},
                             "ruckus_fastiron": {"3       Disable None    None None  None  No  1    0   001b.ed6b.2002          ": ("3", "Disable", "None"), "1/1/1      Up      Forward Full 10G   11    Yes N/A  0   c0c5.2050.a500  001-rk-mdf1": ("1/1/1", "Up", "10G")},
                             "cisco_smb": {"gi1      1G-Copper    Full    100   Enabled  Off  Up          Disabled Off": ("gi1", "Up", "100"), "gi4      1G-Copper      --      --     --     --  Down           --     --": ("gi4", "Down", "--")}}.items():
            for line, expected in lines.items():
                with self.subTest(line): self.assertEqual(re.match(self.rules(ident)["switch"]["status_row"], line).group("port", "status", "speed"), expected)
        row = self.rules("huawei_vrp")["switch"]["status_row"]
        self.assertEqual([re.match(row, line).group("port", "status") for line in ("GigabitEthernet0/0/2        up(l) up        0.01%  0.01%          0          0", "GigabitEthernet0/0/1        ^down  down         0%     0%          0          0")],
                         [("GigabitEthernet0/0/2", "up"), ("GigabitEthernet0/0/1", "^down")])
        self.assertIsNone(re.match(row, "Vlanif1                     up    up           --     --          0          0"))

    def test_huawei_routers_and_cloudengine_are_not_claimed(self):
        rule = self.rules("huawei_vrp")["fingerprint"]
        self.assertTrue(re.search(rule, "VRP (R) software, Version 5.170 (S7700 V200R010C00SPC600)"))
        for other in ("Version 5.170 (AR6280 V300R019C10SPC300)", "Version 8.180 (NE40E V800R011C00SPC200)", "Version 8.180 (CE6800 V200R005C10)"): self.assertIsNone(re.search(rule, "VRP (R) software, " + other))

    def test_port_lists(self):
        self.assertEqual(lib.port_list("1-3,A1-A2,Trk2,1/1-1/2"), ["1", "2", "3", "A1", "A2", "Trk2", "1/1", "1/2"])
        self.assertEqual(lib.port_list("ethe 1/1/3 to 1/1/5 ethe 1/1/7 lag 1 to 2 "), ["1/1/3", "1/1/4", "1/1/5", "1/1/7"])
        with self.assertRaises(ValueError): lib.port_list("1/1-2/4")

    def test_vlan_and_port_numbers_are_not_confused(self):
        service, device = self.connect("hp_procurve")
        attach(device, service.read_connected(device).links)
        self.assertEqual((device.ports["10"].addresses, device.ports["20"].addresses), ([], []))
        self.assertEqual((device.ports["27"].addresses[0].via, device.ports["25"].neighbors[0].name), ("Trk1", "DIST-01"))

    # Console behavior
    def test_factory_prompts_with_spaces(self):
        for prompt, state in (("ProCurve Switch 2910al-24G#", "hash"), ("HP ProCurve Switch 2510-24>", "user"), ("ICX7150-48P Router>", "user"), ("ICX7150-48P Switch#", "hash"), ("HP-2530(vlan-10)#", "config"), ("Property of Acme Corp #", None)):
            with self.subTest(prompt): self.assertEqual(console_state("banner\n" + prompt)[0], state)

    def test_procurve_screen_codes_and_key_press(self):
        demo = DEMOS["hp_procurve"](); inner, started = Shell(demo, "LAB-2530# "), []
        def console(data):
            if not started: started.append(1); return b"\x1b[1;24r\x1b[24;1HPress any key to continue"
            return inner(data).replace(b"\r\n", b"\x1bE").replace(b"LAB-2530#", b"\x1b[24;1H\x1b[?25hLAB-2530#")
        transport = SerialTransport("COM9", 9600, timeout=2)
        with patch("serial.Serial", return_value=FakeConsole(console)): device = Service(transport, self.store).connect()
        self.assertEqual((device.driver_id, len(device.ports)), ("hp_procurve", 28))

    def test_small_business_login_and_fastiron_enable(self):
        demo = DEMOS["cisco_smb"](); console = Shell(demo, "LAB-SG350#", [("User Name:", "admin"), ("Password:", "pw")])
        with patch("serial.Serial", return_value=FakeConsole(console)): device = Service(SerialTransport("COM9", None, timeout=2, login=lambda request: Login("admin", "pw")), self.store).connect()
        self.assertEqual(device.driver_id, "cisco_smb")
        demo = DEMOS["ruckus_fastiron"](); shell, enabled = Shell(demo, "ICX7150-24 Switch#"), []
        def fastiron(data):
            if data.strip() == b"enable": enabled.append(1); return b"enable\r\nNo password has been assigned yet...\r\nICX7150-24 Switch#"
            return shell(data) if enabled else b"\r\nICX7150-24 Switch>"
        with patch("serial.Serial", return_value=FakeConsole(fastiron)): device = Service(SerialTransport("COM9", None, timeout=2, login=lambda request: Login()), self.store).connect()
        self.assertEqual((device.driver_id, enabled), ("ruckus_fastiron", [1]))

    def test_console_that_swallows_the_first_enter(self):
        presses = []
        def respond(data): presses.append(data); return b"\r\nHP-2530# " if len(presses) > 1 else b""
        found = detect_baud(FakeConsole(respond), listen=.02, reply=.1)
        self.assertEqual((found.baud, len(presses)), (9600, 2))

    def test_pagers_of_each_brand(self):
        for pager in ("-- MORE --, next page: Space, next line: Enter, quit: Control-C", "--More--, next page: Space, next line: Return key, quit: Control-c", "More: <space>,  Quit: q or CTRL+Z, One line: <return>"):
            with self.subTest(pager):
                def respond(data): return b"\r\nLAB#" if data == b"\r" else b" two\r\nLAB#" if data == b" " else b"show version\r\none\r\n" + pager.encode()
                transport = SerialTransport("COM9", 9600, timeout=1)
                with patch("serial.Serial", return_value=FakeConsole(respond)): transport.connect()
                self.assertEqual(transport.probe("show version").split(), ["one", "two"])

    def test_huawei_cursor_steps_are_removed(self): self.assertEqual(clean("GE0/0/1 \x1b[1Dup"), "GE0/0/1up")


if __name__ == "__main__": unittest.main()

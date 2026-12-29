"""Power, speed, edge and voice settings on every brand, and trunks whose commands depend on the software version."""
import re
import tempfile
import unittest
from switch_configurator.library_demo import DEMOS, FastIronDemo, SmallBusinessDemo
from switch_configurator.model import ChangeSet, offered
from switch_configurator.risks import risks
from switch_configurator.samples import SAMPLES
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.undo import reverse
from switch_configurator.vendor_demo import VendorDemoTransport
from switch_configurator.vendors import DRIVERS, get_driver, library as lib

LIBRARIES = ("hpe_comware", "huawei_vrp", "hp_procurve", "ruckus_fastiron", "cisco_smb")


class PortSettingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    def connect(self, ident, demo=None):
        service = Service(demo or (VendorDemoTransport(ident) if ident in SAMPLES else DEMOS[ident]()), self.store)
        return service, service.connect()

    def apply(self, service, name, vlans=None, **patch): return service.apply(service.preview(ChangeSet({name: patch}, vlans or {})))

    def test_every_offered_value_takes_effect_and_can_be_undone(self):
        for ident in (*SAMPLES, *LIBRARIES):
            service, device = self.connect(ident)
            name = next(iter(device.ports))
            for key, values in device.choices.items():
                if key not in device.capabilities: continue
                for value in (*reversed(values), *values):
                    now = service.known.ports[name].config
                    if now[key] == value: continue
                    patch = {key: value}
                    if key == "duplex" and "speed" in service.driver.extras.keys and "link" in service.driver.extras.rules: patch = {"speed": "auto" if value == "auto" else "100", "duplex": value}
                    elif key == "speed" and "link" in service.driver.extras.rules and value != "auto": patch["duplex"] = "full"
                    with self.subTest(brand=ident, **patch):
                        after, path, _ = self.apply(service, name, **patch)
                        self.assertEqual({k: after.ports[name].config[k] for k in patch}, patch)
                        self.assertEqual(service.discover().ports[name].config, after.ports[name].config)
                        back, _ = reverse(path, after)
                        again, _, _ = service.apply(service.preview(back))
                        self.assertEqual(again.ports[name].config, now)
                        self.apply(service, name, **patch)

    def test_what_each_brand_offers(self):
        extra = {ident: self.connect(ident)[1].capabilities - {"description", "enabled", "mode", "access_vlan", "native_vlan", "allowed_vlans"} for ident in (*SAMPLES, *LIBRARIES)}
        everything = {"poe", "speed", "duplex", "portfast", "bpduguard"}
        self.assertEqual(extra, {"arista_eos": {"poe", "portfast", "bpduguard"}, "cisco_nxos": everything - {"poe"} | {"voice_vlan"}, "aruba_cx": everything, "dell_os10": {"portfast", "bpduguard"}, "tplink_jetstream": everything,
                                 "extreme_exos": {"poe", "speed", "duplex"}, "juniper_junos": everything | {"voice_vlan"}, "hpe_comware": everything - {"bpduguard"}, "huawei_vrp": everything - {"bpduguard"},
                                 "hp_procurve": everything, "ruckus_fastiron": everything, "cisco_smb": everything})

    def test_native_commands(self):
        expected = {
            "arista_eos": ({"poe": "never"}, ["poe disabled"]),
            "aruba_cx": ({"poe": "never", "speed": "100", "duplex": "full", "portfast": "enabled"}, ["no power-over-ethernet", "speed 100-full", "spanning-tree port-type admin-edge"]),
            "cisco_nxos": ({"voice_vlan": 20, "portfast": "enabled"}, ["spanning-tree port type edge", "switchport voice vlan 20"]),
            "tplink_jetstream": ({"poe": "never", "portfast": "enabled"}, ["power inline supply disable", "spanning-tree common-config portfast enable"]),
            "extreme_exos": ({"poe": "never", "speed": "100", "duplex": "full"}, ["disable inline-power ports 1", "configure ports 1 auto off speed 100 duplex full"]),
            "juniper_junos": ({"poe": "never", "voice_vlan": 20}, ["set poe interface ge-0/0/0 disable", "set switch-options voip interface ge-0/0/0.0 vlan VOICE"]),
            "hpe_comware": ({"poe": "never", "portfast": "enabled"}, ["undo poe enable", "stp edged-port"]),
            "huawei_vrp": ({"speed": "100", "duplex": "full"}, ["undo negotiation auto", "speed 100", "duplex full"]),
            "hp_procurve": ({"poe": "never", "bpduguard": "enabled"}, ["interface 1", "no power-over-ethernet", "exit", "spanning-tree 1 bpdu-protection"]),
            "ruckus_fastiron": ({"poe": "never", "speed": "100", "duplex": "full"}, ["no inline power", "speed-duplex 100-full"]),
            "cisco_smb": ({"poe": "never", "speed": "100", "duplex": "half"}, ["power inline never", "no negotiation", "speed 100", "duplex half"])}
        for ident, (patch, commands) in expected.items():
            with self.subTest(ident):
                service, device = self.connect(ident)
                sent = service.preview(ChangeSet({next(iter(device.ports)): patch})).commands
                self.assertIn("\n".join(commands), "\n".join(sent))

    def test_power_is_offered_only_where_the_switch_reports_it(self):
        for ident in ("aruba_cx", "ruckus_fastiron", "hp_procurve", "juniper_junos"):
            with self.subTest(ident):
                service, device = self.connect(ident)
                with self.assertRaisesRegex(ValueError, "able to supply power"): service.preview(ChangeSet({list(device.ports)[-1 if ident in SAMPLES else 24]: {"poe": "never"}}))
                demo = VendorDemoTransport(ident) if ident in SAMPLES else DEMOS[ident]()
                original, table = demo.command, service.driver.extras.power["command"]
                demo.command = lambda command: (DEMOS[ident].errors if ident in DEMOS else "% Invalid command") if command == table else original(command)
                service, device = self.connect(ident, demo)
                self.assertNotIn("poe", device.capabilities)
                self.assertFalse([w for w in device.warnings if table in w])
                with self.assertRaisesRegex(ValueError, "does not support: poe"): service.preview(ChangeSet({next(iter(device.ports)): {"poe": "never"}}))

    def test_cutting_power_to_a_device_is_pointed_out(self):
        _, device = self.connect("ruckus_fastiron")
        warned = lambda name, value: [r for r in risks(device, ChangeSet({name: {"poe": value}})) if "switch off" in r]
        self.assertEqual((device.ports["1/1/1"].poe, device.ports["1/1/3"].poe), ("on", "off"))
        self.assertEqual([len(warned("1/1/1", "never")), len(warned("1/1/1", "auto")), len(warned("1/1/3", "never"))], [1, 0, 0])

    def test_speed_and_duplex_that_belong_together(self):
        service, device = self.connect("hp_procurve")
        for patch in ({"speed": "100"}, {"duplex": "full"}, {"speed": "auto", "duplex": "full"}):
            with self.subTest(patch), self.assertRaisesRegex(ValueError, "sets speed and duplex together"): service.preview(ChangeSet({"1": patch}))
        with self.assertRaisesRegex(ValueError, "speed cannot be 1000"): service.preview(ChangeSet({"1": {"speed": "1000", "duplex": "full"}}))
        self.apply(service, "1", speed="100", duplex="full")
        after, _, _ = self.apply(service, "1", speed="auto")
        self.assertEqual((after.ports["1"].config["speed"], after.ports["1"].config["duplex"]), ("auto", "auto"))

    def test_voice_vlan_needs_an_access_port(self):
        for ident in ("cisco_nxos", "juniper_junos"):
            service, device = self.connect(ident); first, second = device.ports
            after, _, _ = self.apply(service, first, voice_vlan=20)
            self.assertEqual(after.ports[first].config["voice_vlan"], 20)
            after, _, _ = self.apply(service, first, voice_vlan=0)
            self.assertEqual(after.ports[first].config["voice_vlan"], 0)
            with self.assertRaisesRegex(ValueError, "access mode"): service.preview(ChangeSet({second: {"voice_vlan": 20}}))

    def test_junos_edge_ports_need_rstp(self):
        driver, sample = get_driver("juniper_junos"), dict(SAMPLES["juniper_junos"])
        sample[driver.running_command] = sample[driver.running_command].replace("set protocols rstp interface ge-0/0/1\n", "")
        device = driver.parse(sample)
        self.assertNotIn("portfast", device.capabilities); self.assertIsNone(device.ports["ge-0/0/0"].config["portfast"])

    def test_published_power_tables(self):
        rows = {"ruckus_fastiron": {"1/1/1  On    On     5070     9500      802.3af   n/a      3   n/a": ("1/1/1", "On")},
                "hp_procurve": {"  1      | Yes    low      usage 5 W   Phone-1     Delivering   0": ("1", "Yes")},
                "juniper_junos": {" ge-0/0/0    Enabled      ON     17.5W(L)   Low(L)         16.2W           4": ("ge-0/0/0", "Enabled")},
                "extreme_exos": {"1      Enabled   90000 mW   Low        802.3af-only                 Y": ("1", "Enabled")},
                "huawei_vrp": {"GigabitEthernet0/0/1  off          enable   disable  Low       Detecting": ("GigabitEthernet0/0/1", "enable")},
                "cisco_smb": {"gi1       Auto   On         12.0 (25.800)  4   low": ("gi1", "Auto"), "gi1/0/3   IP Phone   Never  Off  low": ("gi1/0/3", "Never")}}
        for ident, lines in rows.items():
            for line, expected in lines.items():
                with self.subTest(line): self.assertEqual(re.match(get_driver(ident).extras.power["row"], line).group("port", "state"), expected)
        for ident, title in (("ruckus_fastiron", "Port   Admin Oper   --Power(mWatts)--"), ("hp_procurve", "  Port   | Enable Priority By"), ("cisco_smb", "Interface Admin  Oper")):
            self.assertIsNone(re.match(get_driver(ident).extras.power["row"], title))

    def test_profiles_use_the_nearest_value_the_switch_accepts(self):
        _, device = self.connect("cisco_smb")
        self.assertEqual([offered(device, "portfast", v) for v in ("enabled", "disabled")], ["enabled", "default"])
        self.assertEqual((offered(device, "bpduguard", "disabled"), offered(device, "speed", "1000"), offered(device, "mode", "trunk")), ("disabled", None, "trunk"))

    # Trunks that depend on the software version
    def test_newer_fastiron_trunks(self):
        service, device = self.connect("ruckus_fastiron")
        plan = service.preview(ChangeSet({"1/1/3": {"mode": "trunk", "native_vlan": 10, "allowed_vlans": "20"}}))
        self.assertEqual(plan.commands, ["configure terminal", "vlan 20", "tagged ethernet 1/1/3", "exit", "end"])
        service.apply(plan)
        after, _, _ = self.apply(service, "1/1/3", native_vlan=20, allowed_vlans="10")
        self.assertEqual([after.ports["1/1/3"].config[k] for k in ("native_vlan", "allowed_vlans")], [20, "10"])
        after, _, _ = self.apply(service, "1/1/3", mode="access", access_vlan=10)
        self.assertEqual([after.ports["1/1/3"].config[k] for k in ("mode", "access_vlan", "allowed_vlans")], ["access", 10, "none"])

    def test_fastiron_leaves_an_unlisted_untagged_vlan_alone(self):
        service, device = self.connect("ruckus_fastiron")
        self.assertIsNone(device.ports["1/2/1"].config["native_vlan"])
        plan = service.preview(ChangeSet({"1/2/1": {"allowed_vlans": "10"}}))
        self.assertEqual(plan.commands, ["configure terminal", "vlan 20", "no tagged ethernet 1/2/1", "exit", "end"])
        service.apply(plan)
        with self.assertRaisesRegex(ValueError, "does not list VLAN 1"): service.preview(ChangeSet({"1/2/1": {"native_vlan": 1}}))

    def test_older_fastiron_trunks_stay_view_only(self):
        demo = FastIronDemo(); demo.release = "08.0.30uT313"
        service, device = self.connect("ruckus_fastiron", demo)
        self.assertFalse(device.ports["1/2/1"].manageable)
        self.assertTrue([w for w in device.warnings if "trunk ports are shown" in w])
        with self.assertRaisesRegex(ValueError, "cannot be edited yet"): service.preview(ChangeSet({"1/1/3": {"mode": "trunk", "native_vlan": 10, "allowed_vlans": "20"}}))

    def test_small_business_trunks_by_generation(self):
        service, _ = self.connect("cisco_smb")
        plan = service.preview(ChangeSet({"gi3": {"mode": "trunk", "native_vlan": 1, "allowed_vlans": "1,10"}}))
        self.assertEqual(plan.commands, ["configure terminal", "interface gi3", "switchport mode trunk", "switchport trunk native vlan 1", "switchport trunk allowed vlan remove 2-9,11-4094", "exit", "end"])
        self.assertEqual(service.apply(plan)[0].ports["gi3"].config["allowed_vlans"], "1,10")
        old = type("OldDemo", (SmallBusinessDemo,), {"release": "1.4.11.5"})()
        service, device = self.connect("cisco_smb", old)
        self.assertEqual(device.ports["gi25"].config["allowed_vlans"], "10,20")
        plan = service.preview(ChangeSet({"gi25": {"allowed_vlans": "20,40"}}, {40: "CAMERAS"}))
        self.assertIn("switchport trunk allowed vlan remove 10\nswitchport trunk allowed vlan add 40", "\n".join(plan.commands))
        self.assertEqual(service.apply(plan)[0].ports["gi25"].config["allowed_vlans"], "20,40")
        for allowed, reason in (("1,10", "leave out the native"), ("10,99", "Create every"), ("all", "leave out the native")):
            with self.assertRaisesRegex(ValueError, reason): service.preview(ChangeSet({"gi25": {"allowed_vlans": allowed}}))

    def test_versions_are_compared_as_numbers(self):
        rules = {"a": 1, "b": {"x": 1, "y": 2}, "versions": [{"from": "08.0.80", "a": 2, "b": {"y": 3}}, {"from": "10", "a": 4}]}
        self.assertEqual([lib.for_version(rules, v)["a"] for v in ("08.0.30u", "08.0.80", "08.0.95hT213", "10.0.10", "Unknown version")], [1, 2, 2, 4, 1])
        self.assertEqual(lib.for_version(rules, "08.0.95")["b"], {"x": 1, "y": 3})

    def test_a_library_with_a_wrong_setting_is_refused(self):
        import tomllib
        text = (lib.FOLDER / "ruckus_fastiron.toml").read_text(encoding="utf-8")
        for old, new, reason in (('auto = ["inline power"], never', 'auto = ["inline power"], off', "unknown value"), ("[switch.settings.bpduguard]", "[switch.settings.guard]", "Unknown setting"),
                                 ('command = "show inline power"', 'command = "reload"', "Not a permitted read"), ('from = "08.0.80"', 'from = "new"', "version number"), ("tag_out = [", "tags = [", "tag_out")):
            with self.subTest(reason), self.assertRaisesRegex(lib.LibraryError, reason): lib.build(tomllib.loads(text.replace(old, new)))


if __name__ == "__main__": unittest.main()

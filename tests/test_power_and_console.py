import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch
from switch_configurator import vendors
from switch_configurator.console_probe import detect_baud, readable
from switch_configurator.library_demo import DEMOS, PowerDemo
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import Login, SerialTransport, console_state
from switch_configurator.vendors import library as lib
from fake_console import FakeConsole
from test_libraries import Prompted

PROMPT = {"apc_ups": "apc>", "cyberpower_ups": "CyberPower > ", "opengear": "$ ", "lantronix_slc": "[LAB-SLC]> "}


class PowerAndConsoleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)
        self.logged = []

    def connect(self, ident):
        service = Service(DEMOS[ident](), self.store, self.logged.append)
        return service, service.connect()

    def row(self, device, key, title="Serial ports"): return next(r for r in device.tables[title] if r["port"] == key)

    def test_discovery_only_reads(self):
        for ident, host, model, version in (("apc_ups", "LAB-UPS", "Smart-UPS 1500", "UPS 09.3 (ID18)"), ("cyberpower_ups", "LAB-CYBER", "OL1000XL", "1.0.3"),
                                            ("opengear", "LAB-CONSOLE", "IM72xx", "4.13.1"), ("lantronix_slc", "LAB-SLC", "SLC 16", "7.5")):
            with self.subTest(ident):
                service, device = self.connect(ident)
                self.assertEqual((device.driver_id, device.hostname, device.model, device.version), (ident, host, model, version))
                self.assertFalse([c for c in service.transport.sent if not lib.read_only(c)])

    def test_over_a_serial_console(self):
        for ident, prompt in PROMPT.items():
            with self.subTest(ident):
                console = Prompted(DEMOS[ident](), prompt, [("Login Name: ", "admin"), ("Password: ", "pw")])
                transport = SerialTransport("COM9", None, timeout=2, login=lambda request: Login("admin", "pw"))
                with patch("serial.Serial", return_value=FakeConsole(console)): device = Service(transport, self.store).connect()
                self.assertEqual((device.driver_id, transport.baud), (ident, 9600))

    def test_ups_readings(self):
        _, device = self.connect("apc_ups")
        self.assertEqual((device.facts["Status"], device.facts["Runtime left"], device.facts["Battery charge"]), ("Online - Green Mode", "1 hr 26 min 0 sec", "100.0 %"))
        self.assertEqual(len(device.tables["Status"]), 17)
        self.assertNotIn("E000", [r["reading"] for r in device.tables["Status"]])

    def test_apc_power_strip_and_ups_are_told_apart(self):
        self.assertEqual(Service(PowerDemo(), self.store).connect().driver_id, "apc_rpdu")
        self.assertEqual(self.connect("apc_ups")[1].driver_id, "apc_ups")

    def test_whole_device_actions(self):
        for ident, name, command in (("apc_ups", "Rack 2 UPS", 'system -n "Rack 2 UPS"'), ("cyberpower_ups", "Rack-2", "sys name Rack-2")):
            with self.subTest(ident):
                service, device = self.connect(ident)
                plan = service.driver.plan(device, "ups_rename", [], name)
                self.assertEqual(plan.commands, [command])
                self.assertEqual(service.act(plan).hostname, name)
                test = service.driver.plan(service.discover(), "ups_test", []); self.assertEqual(test.action.prove, "")
                service.act(test); self.assertTrue(service.transport.tested)

    def test_unreported_fact_is_not_claimed_as_proven(self):
        service, device = self.connect("apc_ups"); del device.facts["Name"]
        self.assertEqual(service.driver.plan(device, "ups_rename", [], "X1").action.prove, "")

    def test_whole_device_action_stops_if_another_device_answers(self):
        service, device = self.connect("apc_ups"); plan = service.driver.plan(device, "ups_test", [])
        service.transport.name = "OTHER-UPS"
        with self.assertRaisesRegex(RuntimeError, "Nothing was sent"): service.act(plan)
        self.assertFalse(service.transport.tested)

    def test_unsafe_values_are_refused(self):
        for ident, action, keys in (("apc_ups", "ups_rename", []), ("opengear", "port_rename", ["1"]), ("lantronix_slc", "port_rename", ["1"])):
            service, device = self.connect(ident)
            for value in ("", 'a" -x "b', "$(reboot)", "a;reboot", "`reboot`", "a\nb", "a\\"):
                with self.subTest((ident, value)), self.assertRaises(ValueError): service.driver.plan(device, action, keys, value)
        with self.assertRaises(ValueError): self.connect("opengear")[0].driver.plan(device, "port_speed", ["1"], "9601")

    def test_opengear_ports(self):
        service, device = self.connect("opengear")
        self.assertEqual(len(device.tables["Serial ports"]), 16)
        self.assertEqual({k: self.row(device, "2")[k] for k in ("name", "speed", "data_bits", "parity")}, dict(name="Firewall", speed="115200", data_bits="8", parity="None"))
        plan = service.driver.plan(device, "port_rename", ["10"], "Branch router")
        self.assertEqual(plan.commands, ['config -s config.ports.port10.label="Branch router"', "config -r serialconfig"])
        after = service.act(plan); self.assertEqual((self.row(after, "10")["name"], self.row(after, "1")["name"], service.transport.applied), ("Branch router", "Core switch", 1))
        after = service.act(service.driver.plan(after, "port_speed", ["10"], "115200")); self.assertEqual(self.row(after, "10")["speed"], "115200")

    def test_opengear_secrets_are_never_kept(self):
        service, device = self.connect("opengear")
        self.assertNotIn("hunter2", "\n".join(self.logged) + device.running)
        self.assertIn("config.ports.port3.password (hidden)", device.running)
        service.act(service.driver.plan(device, "port_speed", ["3"], "19200"))
        self.assertFalse([p for p in self.store.root.rglob("*") if p.is_file() and b"hunter2" in p.read_bytes()])

    def test_lantronix_settings_are_read_when_asked(self):
        service, device = self.connect("lantronix_slc")
        self.assertEqual((len(device.tables["Serial ports"]), self.row(device, "7")["name"], self.row(device, "2")["speed"]), (16, "SLC -251", ""))
        device = service.details(device, "Serial ports", ["2"])
        self.assertEqual({k: v for k, v in self.row(device, "2").items()}, dict(port="2", name="Port-2", speed="9600", data_bits="8", parity="none", stop_bits="1", flow_control="xon/xoff", ssh="enabled", ssh_port="3002", telnet="disabled", telnet_port="2002"))
        plan = service.driver.plan(device, "port_flow_control", ["2"], "rts/cts"); self.assertEqual(plan.commands, ["set deviceport port 2 flowcontrol rts/cts"])
        self.assertEqual(self.row(service.act(plan), "2")["flow_control"], "rts/cts")
        plan = service.driver.plan(service.discover(), "port_rename", ["2"], "Edge-1"); self.assertEqual(self.row(service.act(plan), "2")["name"], "Edge-1")

    def test_lantronix_change_made_by_someone_else_stops_the_action(self):
        service, device = self.connect("lantronix_slc"); device = service.details(device, "Serial ports", ["2"])
        plan = service.driver.plan(device, "port_speed", ["2"], "115200"); service.transport.ports[2]["baud"] = "19200"
        with self.assertRaisesRegex(RuntimeError, "Nothing was sent"): service.act(plan)

    def test_lantronix_published_names(self):
        table = lib.Table(**tomllib.loads((lib.FOLDER / "lantronix_slc.toml").read_text(encoding="utf-8"))["tables"][0])
        rows = table.read("___Current Device Port\nNames___________\n01 - SCS_ALIAS_Test 05 - Port-5\n02 - Port-2 06 - Port-6\n03 - Port-3 07 - SLC -251\n04 - Port-4 08 - Port-8")
        self.assertEqual({r["port"]: r["name"] for r in rows}, {"1": "SCS_ALIAS_Test", "5": "Port-5", "2": "Port-2", "6": "Port-6", "3": "Port-3", "7": "SLC -251", "4": "Port-4", "8": "Port-8"})

    def test_lantronix_pages_long_answers_with_space(self):
        demo, waiting, spaces = DEMOS["lantronix_slc"](), [], []
        def console(data):
            if waiting and data == b" ": spaces.append(1); return b"\r" + waiting.pop()
            line = data.decode().rstrip("\r"); output = demo.command(line).split("\n") if line else []
            end = "\r\n[LAB-SLC]> "
            if len(output) < 25: return (line + "\r\n" + "\r\n".join(output) + end).encode()
            waiting.append(("\r\n".join(output[24:]) + end).encode())
            return (line + "\r\n" + "\r\n".join(output[:24]) + "\r\n<waiting>").encode()
        transport = SerialTransport("COM9", 9600, timeout=3); transport.page_pause = .3
        with patch("serial.Serial", return_value=FakeConsole(console)):
            service = Service(transport, self.store); device = service.connect()
            output = transport.command("show deviceport port 2")
        self.assertEqual(len(spaces), 1); self.assertNotIn("<waiting>", output); self.assertIn("Max size of files: 2048", output)

    # Prompts
    def test_prompts(self):
        for prompt, state in (("CyberPower > ", "cyberpower"), ("[SLC251glenn]> ", "bracket"), ("$ ", "shell"), ("# ", "shell"), ("root@im7200:~# ", "shell"), ("[Enter 1-4]> ", None),
                              ("im7200 login: ", "username"), ("Switch#", "hash"), ("root@ex2200#", "config"), ("######", None), ("Total: $", None)):
            with self.subTest(prompt): self.assertEqual(console_state("banner\n" + prompt)[0], state)

    def test_bare_linux_prompt_reveals_the_speed(self):
        self.assertTrue(readable(b"\r\n$ ")); self.assertTrue(readable(b"\r\n# "))
        for noise in (b"$", b"# ", b"\r\n$", b"\n\xf8$ "): self.assertFalse(readable(noise))
        self.assertEqual(detect_baud(FakeConsole(lambda data: b"\r\n$ "), listen=.02, reply=.1).baud, 9600)

    def test_unknown_linux_device_is_only_asked_one_question(self):
        sent = []
        def shell(data):
            line = data.decode().strip("\r\x15"); sent.append(line)
            return f"{line}\r\n{'sh: ' + line.split()[0] + ': not found' if line else ''}\r\n# ".encode()
        with patch("serial.Serial", return_value=FakeConsole(shell)), self.assertRaisesRegex(ValueError, "Unknown or unsupported"): Service(SerialTransport("COM9", 9600, timeout=2), self.store).connect()
        self.assertEqual([c for c in sent if c], ["config -g config.ports"])

    # Library rules
    def test_exact_read_commands(self):
        for command in ("cat /etc/version", "config -g config.ports", "admin version", "ups info show", "sys show", "system", "detstatus -all"): self.assertTrue(lib.read_only(command), command)
        for command in ("config -s config.ports.port1.speed=9600", "config -g config", "config -g config.ports; reboot", "config -d config.ports", "cat /etc/shadow", "admin reboot", "sys reset all", "ups -c off", 'system -n "x"', "upsbatt test", "ups info show\nreboot"):
            self.assertFalse(lib.read_only(command), command)

    def test_library_mistakes_are_named(self):
        good = tomllib.loads((lib.FOLDER / "lantronix_slc.toml").read_text(encoding="utf-8"))
        for change, message in ((lambda d: d["tables"][0].update(more="admin reboot {port}"), "Not a permitted read"), (lambda d: d["tables"][0].update(more="show x {nothing}"), "more uses a value"), (lambda d: d["tables"][0].pop("fields"), "fields go with"),
                                (lambda d: d["tables"][0].pop("row"), "either row or record"), (lambda d: d["actions"][0].update(table=""), "no table to take"), (lambda d: d.update(hide="secret .*"), "hide needs one group")):
            data = tomllib.loads((lib.FOLDER / "lantronix_slc.toml").read_text(encoding="utf-8")); change(data)
            with self.subTest(message), self.assertRaisesRegex(lib.LibraryError, message): lib.build(data)
        self.assertEqual(lib.build(good).id, "lantronix_slc")


if __name__ == "__main__": unittest.main()

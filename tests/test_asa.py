"""Cisco ASA. The configurations here are written from Cisco's documentation, not captured from hardware."""
import tempfile
import unittest
from unittest.mock import patch
from switch_configurator.provisioning.demo import Demo, SAMPLES
from switch_configurator.provisioning.drivers import CiscoASA, IOSRouter
from switch_configurator.provisioning.model import Intent
from switch_configurator.provisioning.service import ProvisioningService
from switch_configurator.provisioning.transport import SSHTransport
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import Login, SerialTransport, console_state
from fake_console import FakeConsole
from test_router_console import Router

IDENTITY, RUNNING = SAMPLES["cisco_asa"]
IN, OUT = "GigabitEthernet1/2", "GigabitEthernet1/1"
RULE = dict(id="200", source="10.20.0.0/24", destination="0.0.0.0/0", in_interface=IN, out_interface=OUT, protocol="tcp", port="443", action="allow")


def snapshot(running=RUNNING): return CiscoASA().parse(running, IDENTITY)


class AsaTests(unittest.TestCase):
    def test_home_internet_setup(self):
        with tempfile.TemporaryDirectory() as folder:
            service = ProvisioningService("cisco_asa", Demo("cisco_asa"), Store(folder)); service.connect()
            plan = service.preview(Intent(interfaces=[dict(name=IN, address="10.20.0.1/24")], routes=[dict(id="1", destination="0.0.0.0/0", gateway="192.0.2.1", interface=OUT)],
                                          policies=[RULE], nat=[dict(id="1", source="10.20.0.0/24", out_interface=OUT)]))
            self.assertEqual(plan.commands, ["configure terminal", "interface " + IN, "ip address 10.20.0.1 255.255.255.0", "exit", "route outside 0.0.0.0 0.0.0.0 192.0.2.1 1",
                "access-list VSC_200 extended permit tcp 10.20.0.0 255.255.255.0 any eq 443", "access-group VSC_200 in interface inside",
                "object network VSC_NAT_1", "subnet 10.20.0.0 255.255.255.0", "nat (inside,outside) dynamic interface", "exit", "end"])
            self.assertTrue(any("blocking everything else" in text for text in plan.warnings)); self.assertTrue(any("Ask later" in text for text in plan.warnings))
            after, _ = service.apply(plan)
            self.assertIn("eq https", after.running)
            self.assertTrue(service.save_startup(after).exists())

    def test_nat_seen_in_two_places_and_labels_are_understood(self):
        running = RUNNING.replace("names\n", "names\nname 10.20.0.9 server\nname 192.0.2.2 wan\nobject network A\n subnet 10.20.0.0 255.255.255.0\n").replace("ip address 192.0.2.2", "ip address wan").replace(": end", "object network A\n nat (inside,outside) dynamic interface\naccess-list X extended permit tcp any4 host server eq www\n: end")
        snap = snapshot(running)
        self.assertEqual(snap.facts["objects"]["A"], {"subnet": "subnet 10.20.0.0 255.255.255.0", "nat": "nat (inside,outside) dynamic interface"})
        self.assertEqual(snap.facts["acls"]["X"]["rules"], ["permit tcp any host 10.20.0.9 eq 80"]); self.assertEqual(snap.interfaces[OUT]["address"], "192.0.2.2/24")

    def test_view_only_cases(self):
        self.assertFalse(snapshot().interfaces["GigabitEthernet1/3"]["editable"])  # no name
        for old, new in (("names\n", "names\nfailover\n"), ("names\n", "names\nfirewall transparent\n"), ("9.1(7)\n!", "9.1(7) <context>\n!"), ("names\n", "names\ncontext admin\n config-url disk0:/admin.cfg\n")):
            ports = snapshot(RUNNING.replace(old, new)).interfaces
            self.assertFalse(any(port["editable"] or "enabled" in port for port in ports.values()), new)
        self.assertTrue(snapshot(RUNNING.replace("names\n", "names\nno failover\n")).interfaces[OUT]["editable"])
        for address in ("dhcp setroute", "pppoe setroute", "192.0.2.2 255.255.255.0 standby 192.0.2.3"):
            self.assertFalse(snapshot(RUNNING.replace("192.0.2.2 255.255.255.0", address)).interfaces[OUT]["editable"], address)

    def test_5505_puts_addresses_on_vlans(self):
        running = "ASA Version 8.2(5)\nhostname old\ninterface Vlan1\n nameif inside\n security-level 100\n ip address 192.168.1.1 255.255.255.0\ninterface Vlan2\n nameif outside\n security-level 0\n ip address 192.0.2.2 255.255.255.0\ninterface Ethernet0/0\n switchport access vlan 2\ninterface Ethernet0/1\n: end\n"
        snap = snapshot(running)
        self.assertEqual([name for name, port in snap.interfaces.items() if port["editable"]], ["Vlan1", "Vlan2"]); self.assertTrue(snap.interfaces["Ethernet0/1"]["enabled"])
        with self.assertRaisesRegex(ValueError, "8.3"): CiscoASA().plan(Intent(nat=[dict(id="1", source="192.168.1.0/24", out_interface="Vlan2")]), snap)
        snap = snapshot(running.replace(": end", "dhcpd address 192.168.1.5-192.168.1.36 inside\n: end"))
        with self.assertRaisesRegex(ValueError, "DHCP"): CiscoASA().plan(Intent(interfaces=[dict(name="Vlan1", address="10.9.0.1/24")]), snap)

    def test_nothing_existing_is_replaced(self):
        for extra, intent in (("access-group OLD in interface inside", Intent(policies=[RULE])), ("route inside 203.0.113.0 255.255.255.0 10.0.0.1 1", Intent(routes=[dict(id="1", destination="203.0.113.0/24", gateway="192.0.2.1", interface=OUT)])),
                              ("object network VSC_NAT_1\n host 10.0.0.1", Intent(nat=[dict(id="1", source="10.20.0.0/24", out_interface=OUT)]))):
            with self.subTest(extra), self.assertRaisesRegex(ValueError, "already exists|already"): CiscoASA().plan(intent, snapshot(RUNNING.replace(": end", extra + "\n: end")))

    def test_cut_off_configuration_is_refused(self):
        with self.assertRaisesRegex(ValueError, "complete"): snapshot(RUNNING.replace(": end\n", ""))

    def test_reporting_question_is_answered_ask_later(self):
        router = Router("cisco_asa"); replies = []
        def respond(data):
            text = data.decode().strip()
            if text == "configure terminal" and not replies: replies.append(None); return b"configure terminal\r\nWould you like to enable anonymous error reporting to help improve\r\nthe product? [Y]es, [N]o, [A]sk later: "
            if replies == [None]: replies.append(text); return b"A\r\nLAB-ASA(config)# "
            return router(data)
        with tempfile.TemporaryDirectory() as folder, patch("serial.Serial", return_value=FakeConsole(respond)):
            service = Service(SerialTransport("COM9", None, timeout=2, login=lambda request: Login("admin", "pw")), Store(folder)).connect().service
            service.apply(service.preview(Intent(interfaces=[dict(name=IN, address="10.20.0.1/24")])))
        self.assertEqual(replies, [None, "A"])

    def test_no_password_is_set_by_accident(self):
        for text in ("The enable password is not set.  Please set it now.\nEnter  Password: ", "Enter  Password: ****\nRepeat Password: "): self.assertEqual(console_state(text)[0], "newpass")
        self.assertEqual(console_state("ciscoasa> enable\nPassword: ")[0], "password")

    def test_ssh_does_not_change_the_configuration_while_connecting(self):
        self.assertIs(SSHTransport("192.0.2.2", "a", "b", "cisco_asa").options["allow_auto_change"], False)

    def test_ios_rules_are_compared_as_ios_shows_them(self):
        identity, running = SAMPLES["ios_router"]
        rule = RULE | dict(in_interface="GigabitEthernet0/0", out_interface="GigabitEthernet0/1", port="80", destination="203.0.113.5/32")
        driver = IOSRouter(); snap = driver.parse(running.replace(" shutdown\ninterface Vlan20", " ip address 10.20.0.1 255.255.255.0\ninterface Vlan20"), identity)
        plan = driver.plan(Intent(policies=[rule]), snap)
        shown = snap.running.replace("end\n", "ip access-list extended VSC_200\n 10 permit tcp 10.20.0.0 0.0.0.255 host 203.0.113.5 eq www\nend\n").replace(" ip address 192.0.2.2 255.255.255.0", " ip address 192.0.2.2 255.255.255.0\n ip access-group VSC_200 in")
        self.assertEqual(driver.verify(plan, driver.parse(shown, identity)), [])


if __name__ == "__main__": unittest.main()

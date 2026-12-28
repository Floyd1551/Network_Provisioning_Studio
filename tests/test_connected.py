import unittest
from switch_configurator.connected import read_links, attach
from switch_configurator.model import Device, Port


def device(names, running="", vlans=None, driver="cisco_ios"):
    ports = {name: Port(name, status="connected") for name in names}
    return Device("SW", "M", "V", ports, vlans or {1: "default", 10: "STAFF"}, running, driver_id=driver)


CDP = """-------------------------
Device ID: SEP001122334455
Entry address(es):
  IP address: 10.1.1.5
Platform: Cisco IP Phone 8841,  Capabilities: Host Phone Two-port Mac Relay
Interface: GigabitEthernet1/0/1,  Port ID (outgoing port): Port 1
Holdtime : 140 sec

-------------------------
Device ID: core.example.net
Entry address(es):
  IP address: 10.0.0.1
Platform: cisco WS-C4500X-32,  Capabilities: Router Switch IGMP
Interface: TenGigabitEthernet1/1/1,  Port ID (outgoing port): TenGigabitEthernet1/1/9
Management address(es):
  IP address: 10.99.0.1
"""
LLDP = """------------------------------------------------
Local Intf: Gi1/0/2
Chassis id: 0011.2233.4455
Port id: eth0
Port Description: LAN
System Name: ap-lobby

System Description:
Linux access point 6.1
second line

Time remaining: 99 seconds
Management Addresses:
    IP: 10.1.1.9
------------------------------------------------
Local Intf: Te1/1/1
Chassis id: aabb.ccdd.eeff
Port id: Te1/1/9
System Name: core

Total entries displayed: 2
"""
MACS = """          Mac Address Table
-------------------------------------------
Vlan    Mac Address       Type        Ports
----    -----------       --------    -----
 All    0100.0ccc.cccc    STATIC      CPU
  10    0011.2233.4455    DYNAMIC     Gi1/0/1
  20    0011.2233.4455    DYNAMIC     Gi1/0/1
  10    00aa.bbcc.dd01    STATIC      Gi1/0/2
  10    00aa.bbcc.dd02    DYNAMIC     Po1
Total Mac Addresses for this criterion: 5
"""
IOS_PORTS = ["GigabitEthernet1/0/1", "GigabitEthernet1/0/2", "GigabitEthernet1/0/3", "TenGigabitEthernet1/1/1", "TenGigabitEthernet1/1/2"]
CHANNEL = "interface TenGigabitEthernet1/1/1\n channel-group 1 mode active\ninterface TenGigabitEthernet1/1/2\n channel-group 1 mode active\n!\n"


class CiscoTests(unittest.TestCase):
    def setUp(self):
        self.device = device(IOS_PORTS, CHANNEL)
        attach(self.device, read_links(self.device, [CDP, LLDP], [MACS]))

    def test_cdp_and_lldp_describe_each_neighbor_once(self):
        phone = self.device.ports[IOS_PORTS[0]].neighbors
        self.assertEqual([(n.name, n.port, n.platform, n.address) for n in phone], [("SEP001122334455", "Port 1", "Cisco IP Phone 8841", "10.1.1.5")])
        ap = self.device.ports[IOS_PORTS[1]].neighbors[0]
        self.assertEqual((ap.name, ap.port, ap.platform, ap.address), ("ap-lobby", "eth0", "Linux access point 6.1", "10.1.1.9"))
        core = self.device.ports[IOS_PORTS[3]].neighbors
        self.assertEqual([(n.name, n.address) for n in core], [("core.example.net", "10.0.0.1")])

    def test_addresses_skip_cpu_and_follow_port_channels(self):
        seen = lambda i: [(a.mac, a.vlan, a.via) for a in self.device.ports[IOS_PORTS[i]].addresses]
        self.assertEqual(seen(0), [("0011.2233.4455", "10", ""), ("0011.2233.4455", "20", "")])
        self.assertEqual(seen(1), [("00aa.bbcc.dd01", "10", "")])
        self.assertEqual(seen(3), [("00aa.bbcc.dd02", "10", "Po1")])
        self.assertEqual(seen(3), seen(4))

    def test_no_neighbor_is_not_confused_with_not_read(self):
        self.assertEqual(self.device.ports[IOS_PORTS[2]].neighbor, "None reported")
        other = device(IOS_PORTS)
        attach(other, read_links(other, ["% CDP is not enabled", "% LLDP is not enabled"], []))
        self.assertEqual(other.ports[IOS_PORTS[0]].neighbor, "Not reported")

    def test_old_ios_table_supplies_the_local_port_missing_from_detail(self):
        text = "Capability codes:\nDevice ID           Local Intf     Hold-time  Capability      Port ID\nap-with-a-very-long-Gi1/0/2        120        B,W             0011.2233.4455\nprinter             Gi1/0/3        120                        eth0\n\nTotal entries displayed: 2"
        target = device(IOS_PORTS)
        attach(target, read_links(target, [text], []))
        self.assertEqual(target.ports[IOS_PORTS[1]].neighbor, "ap-with-a-very-long-")
        self.assertEqual(target.ports[IOS_PORTS[2]].neighbors[0].port, "eth0")

    def test_two_devices_behind_one_port_are_both_kept(self):
        text = "Device ID: a\nInterface: GigabitEthernet1/0/1,  Port ID (outgoing port): 1\nDevice ID: b\nInterface: GigabitEthernet1/0/1,  Port ID (outgoing port): 2"
        target = device(IOS_PORTS)
        attach(target, read_links(target, [text], []))
        self.assertEqual(target.ports[IOS_PORTS[0]].neighbor, "a, b")


class VendorTests(unittest.TestCase):
    def check(self, driver, port, neighbors, macs, expected, running=""):
        target = device([port], running, driver=driver)
        attach(target, read_links(target, [neighbors], [macs]))
        found, address = target.ports[port].neighbors, target.ports[port].addresses
        self.assertEqual((found[0].name, found[0].port), expected)
        self.assertEqual([(a.mac[-2:], a.vlan) for a in address], [("01", "10")])

    def test_nxos(self):
        self.check("cisco_nxos", "Ethernet1/1", "Chassis id: aabb.ccdd.eeff\nPort id: Ethernet1/49\nLocal Port id: Eth1/1\nPort Description: x\nSystem Name: spine\nSystem Description: Cisco NX-OS\n",
                   "*   10     00aa.bbcc.dd01   dynamic  0         F      F    Eth1/1", ("spine", "Ethernet1/49"))

    def test_eos(self):
        self.check("arista_eos", "Ethernet1", 'Interface Ethernet1 detected 1 LLDP neighbors:\n\n  Neighbor 001c.7300.0001/Ethernet5, age 10 seconds\n  - Chassis ID type: MAC address (4)\n    Chassis ID     : 001c.7300.0001\n  - Port ID type: Interface name(5)\n    Port ID     : "Ethernet5"\n  - System Name: "spine1"\n    Management Address        : 10.0.0.1\n',
                   "  10    00aa.bbcc.dd01    DYNAMIC     Et1        1       0:01:00 ago", ("spine1", "Ethernet5"))

    def test_aruba(self):
        self.check("aruba_cx", "1/1/1", "LOCAL-PORT  CHASSIS-ID         PORT-ID     PORT-DESC    TTL      SYS-NAME\n-----------------------\n1/1/1       38:21:c7:5e:1f:c0  1/1/25                   120      CORE",
                   "MAC Address          VLAN     Type       Port\n00:aa:bb:cc:dd:01    10       dynamic    1/1/1", ("CORE", "1/1/25"))

    def test_dell(self):
        self.check("dell_os10", "ethernet1/1/2", "Loc PortID          Rem Host Name        Rem Port Id               Rem Chassis Id\n----------\nethernet1/1/2       leaf-2               ethernet1/1/53            90:b1:1c:00:00:09",
                   "10      00:aa:bb:cc:dd:01      dynamic      ethernet1/1/2", ("leaf-2", "ethernet1/1/53"))

    def test_junos(self):
        self.check("juniper_junos", "ge-0/0/0", "Local Interface    Parent Interface    Chassis Id          Port info          System Name\nge-0/0/0           -                   00:1f:12:00:00:01   ge-0/0/5           dist",
                   "   STAFF               00:aa:bb:cc:dd:01   D        -   ge-0/0/0.0             0         0", ("dist", "ge-0/0/5"))

    def test_exos(self):
        self.check("extreme_exos", "1", "Port     Neighbor Chassis ID      Neighbor Port ID          TTL     Age     System Name\n=====\n1        00:04:96:00:00:01        1:25                      120     15      CORE",
                   "00:aa:bb:cc:dd:01             STAFF(0010) 0045 d m           1", ("CORE", "1:25"))

    def test_jetstream(self):
        self.check("tplink_jetstream", "gigabitEthernet 1/0/1", "gigabitEthernet 1/0/1:\n  Neighbor index 1:\n  Chassis type: MAC address\n  Chassis ID: 00-0A-EB-00-00-01\n  Port ID type: Interface name\n  Port ID: eth0\n  System name: nas\n",
                   "00-aa-bb-cc-dd-01    10    Gi1/0/1    dynamic    aging", ("nas", "eth0"))


if __name__ == "__main__": unittest.main()

import unittest
from switch_configurator.connected import attach
from switch_configurator.model import Neighbor
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.topology import Link, Network, Node, Subnet, find, merge, port_key, problems, rows, suggest_address, suggest_network, tidy
from switch_configurator.transport import DemoTransport
import tempfile


class TopologyTests(unittest.TestCase):
    def device(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        service = Service(DemoTransport(), Store(folder.name)); device = service.connect(); attach(device, service.read_connected(device).links)
        return device

    def test_a_connected_switch_brings_its_neighbors_once(self):
        device, network = self.device(), Network()
        merge(network, device); first = (len(network.nodes), len(network.links)); self.assertGreater(first[0], 1)
        core = find(network, "DIST-01"); core.x = 999; core.model = "Mine"; core.edited.append("model")
        merge(network, device)
        self.assertEqual((len(network.nodes), len(network.links)), first)
        self.assertEqual((find(network, "dist-01.example.net").x, core.model), (999, "Mine")); self.assertEqual(find(network, device.hostname).kind, "switch")
        self.assertEqual(Network.from_dict(network.to_dict()), network)

    def test_the_other_end_and_a_planned_cable_are_reused(self):
        network = Network(nodes=[Node("LAB-ACCESS-01"), Node("DIST-01", "switch")]); a, b = network.nodes
        network.links.append(Link(a.id, b.id)); device = self.device(); merge(network, device)
        between = [l for l in network.links if {l.a, l.b} == {a.id, b.id}]
        self.assertEqual(len(between), 1); self.assertTrue(between[0].found and between[0].a_port and between[0].b_port)
        other = self.device(); other.hostname = "DIST-01"
        for port in other.ports.values(): port.neighbors = []
        name = next(iter(other.ports)); between[0].b_port = "Gi1/0/1"; other.ports[name].neighbors = [Neighbor("LAB-ACCESS-01.lan", between[0].a_port)]
        merge(network, other); self.assertEqual(len([l for l in network.links if {l.a, l.b} == {a.id, b.id}]), 1)

    def test_a_moved_cable_replaces_the_old_one(self):
        network, device = Network(), self.device()
        for port in device.ports.values(): port.neighbors = []
        port = next(iter(device.ports.values()))
        port.neighbors = [Neighbor("OLD", "1")]; merge(network, device); port.neighbors = [Neighbor("NEW", "1")]; merge(network, device)
        self.assertEqual([network.node(l.b).name for l in network.links], ["NEW"])

    def test_port_names(self):
        self.assertEqual(len({port_key(n) for n in ("GigabitEthernet1/0/1", "Gig 1/0/1", "Gi1/0/1")}), 1)
        self.assertNotEqual(port_key("Gi1/0/1"), port_key("Te1/0/1"))

    def test_tidy_puts_routers_above_and_nothing_overlaps(self):
        network = Network([Node("pc", "computer"), Node("sw1", "switch"), Node("sw2", "switch"), Node("net", "internet"), Node("gw", "router"), Node("spare")]); pc, sw1, sw2, net, gw, spare = network.nodes
        network.links = [Link(net.id, gw.id), Link(gw.id, sw1.id), Link(sw1.id, sw2.id), Link(sw2.id, pc.id), Link(sw2.id, gw.id)]
        tidy(network)
        self.assertTrue(net.y < gw.y < sw1.y <= sw2.y < pc.y); self.assertEqual(len({(n.x, n.y) for n in network.nodes}), 6)

    def test_problems_are_named(self):
        network = Network([Node("sw1", "switch", address="192.168.1.2/24"), Node("SW1.lan", "switch", address="192.168.1.2/24"), Node("c", address="10.0.0.9"), Node("d", address="nope"), Node("e")],
                          subnets=[Subnet(10, "A", "192.168.1.0/24"), Subnet(20, "B", "192.168.0.0/16"), Subnet(20, "C", "x")]); a, b, c, d, _ = network.nodes
        network.links = [Link(a.id, b.id, "Gi1"), Link(a.id, c.id, "gi1"), Link(b.id, c.id), Link(a.id, d.id), Link(a.id, d.id)]
        text = "\n".join(problems(network))
        for part in ("Two devices are called", "share the address", "nope is not a complete", "overlap", "twice", "x is not a network", "outside every network", "used by 2 cables", "joined by 2 cables", "closes a loop", "e is not connected", "no router"): self.assertIn(part, text)
        self.assertEqual(problems(Network()), []); self.assertEqual(len(rows(network)), 5)

    def test_addresses_are_suggested(self):
        network = Network([Node("a", address="192.168.10.2/24")], subnets=[Subnet(10, "", "192.168.10.0/24")])
        self.assertEqual((suggest_network(network, 20), suggest_network(network, 10)), ("192.168.20.0/24", "192.168.1.0/24"))
        self.assertEqual(suggest_address(network, "192.168.10.0/24"), "192.168.10.3/24")
        self.assertEqual(suggest_network(network, 3000), "192.168.1.0/24")


if __name__ == "__main__": unittest.main()

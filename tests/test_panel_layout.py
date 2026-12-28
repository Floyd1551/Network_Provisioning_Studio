import unittest
from switch_configurator.model import natural_key
from switch_configurator.panel_layout import layout, short


def names(prefix, first, last): return [f"{prefix}{n}" for n in range(first, last + 1)]
def shape(members): return [(m.title, [(g.uplink, len(g.cells), g.columns) for g in m.groups]) for m in members]


class LayoutTests(unittest.TestCase):
    def test_stacked_3750x_with_overlapping_uplink_names(self):
        ports = []
        for unit in (1, 2): ports += names(f"GigabitEthernet{unit}/0/", 1, 48) + names(f"GigabitEthernet{unit}/1/", 1, 4) + names(f"TenGigabitEthernet{unit}/1/", 1, 2)
        members = layout(ports, "cisco_ios")
        self.assertEqual(shape(members), [(f"Switch {u}", [(False, 48, 24), (True, 4, 2), (True, 2, 1)]) for u in (1, 2)])
        cells = {c.name: (c.row, c.column) for c in members[0].groups[0].cells}
        self.assertEqual([cells[f"GigabitEthernet1/0/{n}"] for n in (1, 2, 3, 48)], [(0, 0), (1, 0), (0, 1), (1, 23)])
        self.assertEqual([g.title for g in members[0].groups], ["Gi1/0/1–48", "Gi1/1/1–4", "Te1/1/1–2"])

    def test_junos_counts_from_zero(self):
        members = layout(names("ge-0/0/", 0, 23) + names("xe-0/2/", 0, 3), "juniper_junos")
        self.assertEqual(shape(members), [("", [(False, 24, 12), (True, 4, 2)])])
        self.assertEqual([(c.row, c.column) for c in members[0].groups[0].cells[:3]], [(0, 0), (1, 0), (0, 1)])

    def test_surplus_ports_are_uplinks(self):
        for ports, driver, main, up in ((names("GigabitEthernet1/0/", 1, 52), "cisco_ios", 48, 4), (names("1/1/", 1, 28), "aruba_cx", 24, 4),
                                        (names("", 1, 34), "extreme_exos", 34, 0), (names("GigabitEthernet0/", 1, 10), "cisco_ios", 8, 2),
                                        (names("gigabitEthernet 1/0/", 1, 24) + names("ten-gigabitEthernet 1/0/", 25, 28), "tplink_jetstream", 24, 4),
                                        (names("GigabitEthernet1/0/", 1, 36) + names("TenGigabitEthernet1/0/", 37, 48), "cisco_ios", 48, 0),
                                        (names("FastEthernet0/", 1, 24) + names("GigabitEthernet0/", 1, 2), "cisco_ios", 24, 2),
                                        (names("Ethernet1/", 1, 32), "cisco_nxos", 32, 0)):
            with self.subTest(driver=driver, main=main):
                groups = layout(ports, driver)[0].groups
                self.assertEqual((sum(len(g.cells) for g in groups if not g.uplink), sum(len(g.cells) for g in groups if g.uplink)), (main, up))

    def test_breakout_lanes_chassis_slots_and_fex(self):
        eos = layout(names("Ethernet", 1, 48) + [f"Ethernet{p}/{l}" for p in (49, 50) for l in range(1, 5)], "arista_eos")
        self.assertEqual(shape(eos), [("", [(False, 48, 24), (True, 8, 4)])])
        self.assertEqual([c.label for c in eos[0].groups[1].cells[:2]], ["49/1", "49/2"])
        self.assertEqual([m.title for m in layout(names("GigabitEthernet1/", 1, 48) + names("GigabitEthernet2/", 1, 48), "cisco_ios")], ["Slot 1", "Slot 2"])
        self.assertEqual([m.title for m in layout(names("Ethernet1/", 1, 48) + names("Ethernet101/1/", 1, 48), "cisco_nxos")], ["Slot 1", "FEX 101"])

    def test_gaps_stay_and_every_port_is_placed_once(self):
        ports = ["GigabitEthernet1/0/1", "GigabitEthernet1/0/7", "GigabitEthernet1/0/8"]
        cells = layout(ports, "cisco_ios")[0].groups[0].cells
        self.assertEqual([(c.row, c.column) for c in cells], [(0, 0), (0, 3), (1, 3)])
        odd = ["mystery", "GigabitEthernet1/0/1", "Ethernet5"]
        placed = [c.name for m in layout(odd, "cisco_ios") for g in m.groups for c in g.cells]
        self.assertEqual(sorted(placed), sorted(odd))
        self.assertEqual(layout([], "cisco_ios"), [])

    def test_no_two_ports_share_a_position(self):
        ports = sorted(names("GigabitEthernet1/0/", 1, 48) + names("TenGigabitEthernet1/0/", 1, 2) + names("GigabitEthernet1/0/", 49, 52), key=natural_key)
        for group in layout(ports, "cisco_ios")[0].groups:
            spots = [(c.row, c.column) for c in group.cells]
            self.assertEqual(len(spots), len(set(spots)))

    def test_short_names(self):
        self.assertEqual([short(n) for n in ("GigabitEthernet1/0/1", "TenGigabitEthernet1/1/1", "ten-gigabitEthernet 1/0/25", "Ethernet1/1", "ethernet1/1/2", "ge-0/0/0", "1:2")],
                         ["Gi1/0/1", "Te1/1/1", "Te1/0/25", "Eth1/1", "Eth1/1/2", "ge-0/0/0", "1:2"])


if __name__ == "__main__": unittest.main()

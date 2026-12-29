"""A small change reads back only what it touched, without giving up the checks around it."""
import re
import tempfile
import time
import unittest
from switch_configurator.driver import config_blocks
from switch_configurator.model import Address, ChangeSet, Neighbor
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import DemoTransport
from switch_configurator.vendor_demo import demo_transport

GI = "GigabitEthernet1/0/"
WHOLE = {"show version", "show running-config", "show interfaces status", "show vlan brief", "show inventory", "show switch", "show power inline", "show cdp neighbors detail", "show mac address-table"}
NOISE = "1/2, changed state to administratively down\nApr  3 14:39:12.958: %LINK-3-UPDOWN: Interface GigabitEthernet1/0/2, changed state to down\n"


class Recorder(DemoTransport):
    def __init__(self): super().__init__(); self.sent, self.noise, self.after = [], False, None
    def command(self, command):
        self.sent.append(command)
        output = super().command(command)
        if command == "end" and self.after: self.after()
        if self.noise and command == "show running-config": output = NOISE + "Current configuration : 7000 bytes\n" + output.replace("interface GigabitEthernet1/0/3\n", "interface GigabitEthernet1/0/3\n*Apr  3 14:39:13.958: %LINEPROTO-5-UPDOWN: Line protocol on Interface GigabitEthernet1/0/2, changed state to down\n")
        return output


class QuickChangeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.switch = Recorder(); self.store = Store(folder.name); self.service = Service(self.switch, self.store)
        self.device = self.service.connect(); self.switch.sent.clear()

    def apply(self, changes): return self.service.apply(self.service.preview(changes))

    def test_turning_a_port_off_never_reads_the_whole_switch(self):
        after, path, _ = self.apply(ChangeSet({GI + "5": {"enabled": False}}))
        self.assertEqual(WHOLE & set(self.switch.sent), set())
        self.assertLessEqual(len(self.switch.sent), 14)
        self.assertEqual((after.ports[GI + "5"].config["enabled"], after.ports[GI + "5"].status), (False, "disabled"))
        self.assertTrue(self.service.read_connected(after).kept)

    def test_result_is_the_same_as_a_full_read(self):
        after, _, _ = self.apply(ChangeSet({GI + "5": {"enabled": False, "poe": "never"}, GI + "6": {"description": "Printer", "access_vlan": 20}}))
        real = Service(self.switch, self.store).connect()
        self.assertEqual({n: (p.config, p.status, p.vlan, p.poe) for n, p in after.ports.items()}, {n: (p.config, p.status, p.vlan, p.poe) for n, p in real.ports.items()})
        same = self.service.driver.normalize_config
        self.assertEqual(same(after.running), same(real.running)); self.assertEqual(self.service.standing(real)[0], "trial")

    def test_a_second_change_is_quick_too(self):
        self.apply(ChangeSet({GI + "5": {"enabled": False}})); self.switch.sent.clear()
        self.apply(ChangeSet({GI + "5": {"enabled": True}})); self.assertEqual(WHOLE & set(self.switch.sent), set())

    def test_someone_elses_change_is_still_noticed(self):
        plan = self.service.preview(ChangeSet({GI + "5": {"enabled": False}}))
        self.switch.ports[GI + "9"].config["description"] = "Changed elsewhere"
        with self.assertRaisesRegex(RuntimeError, "changed since preview"): self.service.apply(plan)
        self.assertNotIn("configure terminal", self.switch.sent)
        self.assertEqual(self.service.preview(ChangeSet({GI + "5": {"enabled": False}})).device.ports[GI + "9"].config["description"], "Changed elsewhere")

    def test_an_unfinished_edit_on_the_same_port_is_noticed(self):
        """The stamp moves only when the other person leaves configuration mode."""
        plan = self.service.preview(ChangeSet({GI + "5": {"enabled": False}})); stamp = self.switch.stamp()
        self.switch.stamp = lambda: stamp
        self.switch.ports[GI + "5"].config["description"] = "Being edited"
        with self.assertRaisesRegex(RuntimeError, "changed since preview"): self.service.apply(plan)

    def test_without_a_usable_stamp_the_whole_configuration_is_compared(self):
        self.switch.stamp = lambda: "! No configuration change since last restart"
        self.service.discover(); self.switch.sent.clear()
        self.apply(ChangeSet({GI + "5": {"enabled": False}}))
        self.assertIn("show running-config", self.switch.sent); self.assertFalse({"show version", "show inventory", "show cdp neighbors detail"} & set(self.switch.sent))

    def test_a_refused_port_change_is_still_reported(self):
        self.switch.after = lambda: self.switch.ports[GI + "5"].config.update(enabled=True)
        with self.assertRaisesRegex(RuntimeError, "Verification failed"): self.apply(ChangeSet({GI + "5": {"enabled": False}}))

    def test_many_ports_and_vlans_read_the_configuration_but_not_the_software(self):
        for changes in (ChangeSet({GI + str(n): {"enabled": False} for n in range(1, 21)}), ChangeSet({}, {50: "GUEST"})):
            self.switch.sent.clear(); self.apply(changes)
            self.assertFalse({"show version", "show inventory", "show switch", "show cdp neighbors detail"} & set(self.switch.sent))

    def test_what_is_plugged_in_is_kept_and_cleared_where_the_link_went_down(self):
        for n in ("5", "6"): self.device.ports[GI + n].neighbors, self.device.ports[GI + n].addresses = [Neighbor("AP")], [Address("00aa.bb00.0001", "10")]
        self.device.ports[GI + "5"].status = self.device.ports[GI + "6"].status = "connected"
        after, _, _ = self.apply(ChangeSet({GI + "5": {"enabled": False}}))
        self.assertEqual((after.ports[GI + "5"].neighbors, after.ports[GI + "6"].neighbors[0].name), ([], "AP"))

    def test_log_messages_inside_an_answer_are_not_configuration(self):
        clean = self.device; self.switch.noise = True
        noisy = self.service.discover(); same = self.service.driver.normalize_config
        self.assertEqual(noisy.ports[GI + "3"].config, clean.ports[GI + "3"].config)
        self.assertEqual(same(noisy.running), same(clean.running))
        self.assertEqual(same(self.switch.command("show running-config")), same(clean.running))

    def test_a_change_made_elsewhere_meanwhile_is_not_written_to_memory(self):
        """The stamp cannot tell the two changes apart, so writing to memory compares everything."""
        self.switch.after = lambda: self.switch.ports[GI + "9"].config.update(description="Slipped in")
        after, _, _ = self.apply(ChangeSet({GI + "5": {"enabled": False}}))
        with self.assertRaisesRegex(RuntimeError, "nothing was saved"): self.service.save_startup(after)
        self.service.save_startup(self.service.discover())

    def test_a_quick_change_can_be_written_to_memory(self):
        after, _, _ = self.apply(ChangeSet({GI + "5": {"enabled": False}})); self.service.save_startup(after)

    def test_power_state_is_current_after_many_ports(self):
        after, _, _ = self.apply(ChangeSet({GI + str(n): {"poe": "never"} for n in range(1, 21)})); real = Service(self.switch, self.store).connect()
        self.assertEqual([p.poe for p in after.ports.values()], [p.poe for p in real.ports.values()])

    def test_waiting_for_links_is_shared_between_ports(self):
        self.service.settle = 1; real = self.switch.command
        self.switch.command = lambda command: real(command).replace("connected ", "notconnect") if re.fullmatch(r"show interfaces \S+ status", command) else real(command)
        started = time.monotonic(); self.apply(ChangeSet({GI + str(n): {"enabled": True} for n in range(1, 9)})); self.assertLess(time.monotonic() - started, 4)

    def test_other_brands_skip_the_software_version(self):
        transport = demo_transport("arista_eos"); sent = []; real = transport.command
        transport.command = lambda command: (sent.append(command), real(command))[1]
        service = Service(transport, self.store); device = service.connect(); sent.clear()
        name = next(iter(device.ports)); after, _, _ = service.apply(service.preview(ChangeSet({name: {"description": "Desk"}})))
        self.assertNotIn("show version", sent); self.assertEqual(after.ports[name].config["description"], "Desk")


if __name__ == "__main__": unittest.main()

import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QMessageBox
from switch_configurator.provisioning.demo import Demo
from switch_configurator.provisioning.drivers import IOSRouter
from switch_configurator.provisioning.model import Intent
from switch_configurator.provisioning.service import ProvisioningService
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import DemoTransport
from switch_configurator.vendor_demo import demo_transport
from switch_configurator.vendors import get_driver
import test_auto_window
import test_router_console
from test_router_console import Router

PORTS = {"ios_router": "GigabitEthernet0/0", "fortios": "port1", "routeros": "ether1", "junos_routing": "ge-0/0/0"}


class PortAndStartupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    open = test_router_console.RouterConsoleTests.open

    def router(self, ident):
        service = ProvisioningService(ident, Demo(ident), self.store); return service, service.connect()

    def test_port_off_and_on_again(self):
        for ident, port in PORTS.items():
            for console in (False, True):
                with self.subTest(ident, console=console):
                    service = self.open(Router(ident)).service if console else self.router(ident)[0]
                    for state in ("off", "on"):
                        after, _ = service.apply(service.preview(Intent(ports=[dict(name=port, state=state)])))
                        self.assertEqual(after.interfaces[port]["enabled"], state == "on")

    def test_exact_commands(self):
        for ident, wanted in (("ios_router", ["interface GigabitEthernet0/0", "shutdown", "exit", "end"]), ("fortios", ['edit "port1"', "set status down", "next", "end"]),
                              ("routeros", ["/interface disable ether1"]), ("junos_routing", ["set interfaces ge-0/0/0 disable", "commit check", "commit", "exit"])):
            service, _ = self.router(ident)
            self.assertEqual(service.preview(Intent(ports=[dict(name=PORTS[ident], state="off")])).commands[-len(wanted):], wanted)

    def test_address_and_turn_on_together(self):
        service, _ = self.router("ios_router"); port = "GigabitEthernet0/1"
        after, _ = service.apply(service.preview(Intent(interfaces=[dict(name=port, address="10.20.0.1/24")], ports=[dict(name=port, state="on")])))
        self.assertEqual((after.interfaces[port]["address"], after.interfaces[port]["enabled"]), ("10.20.0.1/24", True))

    def test_pointless_or_unsupported_requests_are_refused(self):
        service, snapshot = self.router("ios_router")
        for row in (dict(name="GigabitEthernet0/0", state="on"), dict(name="Gi9/9", state="on"), dict(name="GigabitEthernet0/0", state="maybe")):
            with self.assertRaises(ValueError): service.driver.plan(Intent(ports=[row]), snapshot)
        service, snapshot = self.router("aruba_routing")
        with self.assertRaises(ValueError): service.driver.plan(Intent(ports=[dict(name="1/1/1", state="off")]), snapshot)

    def test_unconfirmed_port_is_reported(self):
        service, _ = self.router("ios_router"); plan = service.preview(Intent(ports=[dict(name="GigabitEthernet0/1", state="on")]))
        real = service.transport.command
        with patch.object(service.transport, "command", side_effect=lambda c: "" if c == "no shutdown" else real(c)):
            with self.assertRaisesRegex(RuntimeError, "not confirmed on"): service.apply(plan)

    def test_drafts_keep_port_entries(self):
        intent = Intent(ports=[dict(name="port1", state="on")]); self.assertEqual(Intent.from_dict(intent.to_dict()), intent)

    def switch(self):
        service = Service(DemoTransport(), self.store); return service, service.connect()

    def test_save_on_switch_and_router(self):
        for service, device in (self.switch(), self.router("ios_router")):
            path = service.save_startup(device)
            self.assertEqual((path / "commands.txt").read_text(), "write memory")
            self.assertEqual(self.store.history()[0][2], "saved to startup"); self.assertTrue((path / "before.cfg").read_text())
        self.assertIn("[OK]", (path / "transcript.txt").read_text())

    def test_save_refuses_unseen_changes_and_unclear_answers(self):
        service, device = self.switch(); real, sent = service.transport.command, []
        service.transport.vlans[77] = "SURPRISE"
        with patch.object(service.transport, "command", side_effect=lambda c: sent.append(c) or real(c)):
            with self.assertRaisesRegex(RuntimeError, "nothing was saved"): service.save_startup(device)
        self.assertNotIn("write memory", sent)
        device = service.discover()
        with patch.object(service.transport, "command", side_effect=lambda c: "Building configuration..." if c == "write memory" else real(c)):
            with self.assertRaisesRegex(RuntimeError, "did not confirm"): service.save_startup(device)
        self.assertIn("save to startup not confirmed", [row[2] for row in self.store.history()])

    def test_extra_confirmation_is_declined(self):
        class Asks(Router):
            asked = b""
            def __call__(self, data):
                if data == b"write memory\r": return b"write memory\r\nOverwrite the previous NVRAM configuration?[confirm]"
                if data == b"n": self.asked = data; return b"\r\nLAB-ROUTER#"
                return super().__call__(data)
        router = Asks("ios_router"); session = self.open(router)
        with self.assertRaisesRegex(RuntimeError, "declined"): session.service.save_startup(session.snapshot)
        self.assertEqual(router.asked, b"n"); self.assertEqual(session.service.discover().hostname, "LAB-ROUTER")

    def test_only_cisco_offers_saving(self):
        self.assertFalse(get_driver("juniper_junos").save_command)
        service = Service(demo_transport("arista_eos"), self.store, driver_id="arista_eos"); device = service.connect()
        with self.assertRaises(ValueError): service.save_startup(device)

    def test_drifting_clock_line_is_not_a_change(self):
        for normalize in (get_driver("cisco_ios").normalize_config, IOSRouter().normalize):
            self.assertEqual(normalize("hostname A\nntp clock-period 36029056\nend"), normalize("hostname A\nntp clock-period 36029101\nend"))


class PortWindowTests(test_router_console.RouterWindowTests):
    def test_turn_on_from_the_card_then_save(self):
        self.plug_router(); pane = self.window.provisioning
        self.assertFalse(pane.on_button.isEnabled())
        pane.tiles.setCurrentRow(1); self.assertTrue(pane.on_button.isEnabled()); self.assertFalse(pane.off_button.isEnabled())
        pane.on_button.click(); self.assertEqual(pane.intent.ports, [dict(name="GigabitEthernet0/1", state="on")])
        self.assertEqual(pane.quick_review.text(), "Review 1 staged change…"); self.assertTrue(pane.quick_review.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No): pane.startup_button.click()
        self.assertNotIn("write memory", self.respond.sent)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as question: pane.startup_button.click()
        self.assertIn("write memory", question.call_args[0][2])
        self.until(lambda: "Saved to startup" in pane.status.text() and not pane.busy)

    def test_switch_save_button(self):
        self.assertFalse(self.window.startup_button.isEnabled()); self.plug(); self.assertTrue(self.window.startup_button.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes): self.window.startup_button.click()
        self.until(lambda: "Saved to startup" in self.window.status.text() and not self.window.busy)


for _name in dir(test_router_console.RouterWindowTests):
    if _name.startswith("test_") and _name not in PortWindowTests.__dict__: setattr(PortWindowTests, _name, None)

if __name__ == "__main__": unittest.main()

"""Bundling ports: making, changing and taking apart, with undo, on every family that supports it."""
import os
import tempfile
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from fake_stack import Stack
from switch_configurator.app import Window
from switch_configurator.bundle_ui import BundleEditor
from switch_configurator.bundles import next_number, touched
from switch_configurator.model import ChangeSet
from switch_configurator.risks import risks
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.undo import possible, reverse
from switch_configurator.vendor_demo import demo_transport

GI = "GigabitEthernet1/0/"
TRUNK = {"mode": "trunk", "native_vlan": 1, "allowed_vlans": "10,20"}
FAMILIES = {"cisco_ios": [GI + "21", GI + "22"], "arista_eos": ["Ethernet1", "Ethernet2"], "cisco_nxos": ["Ethernet1/1", "Ethernet1/2"]}


class BundleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    def open(self, ident="cisco_ios", transport=None):
        service = Service(transport or demo_transport(ident), self.store, driver_id=ident); return service, service.connect()

    def apply(self, service, patch, number=1, **more): return service.apply(service.preview(ChangeSet(bundles={number: patch}, **more)))

    def undo(self, service, path, device): return service.apply(service.preview(reverse(path, device)[0]))[0]

    def picture(self, device): return {n: p.config for n, p in device.ports.items()}, {n: (sorted(b.ports), b.config, b.protocol) for n, b in device.bundles.items()}

    def test_a_bundle_is_made_changed_taken_apart_and_every_step_undone(self):
        for ident, names in FAMILIES.items():
            with self.subTest(ident):
                service, first = self.open(ident)
                made, path, _ = self.apply(service, {"ports": names, **TRUNK})
                bundle = made.bundles[1]
                self.assertEqual((bundle.ports, bundle.config["mode"], bundle.config["allowed_vlans"], bundle.protocol, bundle.status), (names, "trunk", "10,20", "active", "connected"))
                self.assertFalse(any(made.ports[n].manageable for n in names))
                self.assertEqual(self.picture(self.undo(service, path, made)), self.picture(first))
                made, _, _ = self.apply(service, {"ports": names, **TRUNK})
                edited, path, _ = self.apply(service, {"allowed_vlans": "20"})
                self.assertEqual(edited.bundles[1].config["allowed_vlans"], "20")
                self.assertEqual(self.undo(service, path, edited).bundles[1].config, made.bundles[1].config)
                made = service.discover()
                apart, path, _ = self.apply(service, {"ports": []})
                self.assertEqual(apart.bundles, {})
                self.assertTrue(all(apart.ports[n].manageable and apart.ports[n].config["enabled"] for n in names))
                self.assertEqual({apart.ports[n].config["allowed_vlans"] for n in names}, {"10,20"})
                self.assertEqual(self.undo(service, path, apart).bundles, made.bundles)

    def test_exact_commands(self):
        service, _ = self.open()
        a, b = FAMILIES["cisco_ios"]
        vlans = ["switchport mode trunk", "switchport trunk native vlan 1", "switchport trunk allowed vlan 10,20"]
        self.assertEqual(service.preview(ChangeSet(bundles={1: {"ports": [a, b], **TRUNK}})).commands,
                         ["configure terminal", "interface " + a, *vlans, "channel-group 1 mode active", "exit", "interface " + b, *vlans, "channel-group 1 mode active", "exit", "interface Port-channel1", *vlans, "no shutdown", "exit", "end"])
        self.apply(service, {"ports": [a, b], **TRUNK})
        commands = service.preview(ChangeSet(bundles={1: {"ports": []}})).commands
        self.assertEqual(commands[-2:], ["no interface Port-channel1", "end"])  # last, or the switch turns the ports off
        self.assertEqual(commands.count("no channel-group"), 2)

    def test_nexus_turns_lacp_on_once(self):
        service, _ = self.open("cisco_nxos")
        plan = service.preview(ChangeSet(bundles={1: {"ports": FAMILIES["cisco_nxos"], **TRUNK}}))
        self.assertEqual(plan.commands[1], "feature lacp"); service.apply(plan)
        self.apply(service, {"ports": []})
        self.assertNotIn("feature lacp", service.preview(ChangeSet(bundles={1: {"ports": FAMILIES["cisco_nxos"], **TRUNK}})).commands)

    def test_ports_join_and_leave(self):
        service, _ = self.open(); a, b = FAMILIES["cisco_ios"]; c = GI + "23"
        self.apply(service, {"ports": [a, b], **TRUNK})
        after, path, _ = self.apply(service, {"ports": [b, c]})
        self.assertEqual((sorted(after.bundles[1].ports), after.ports[a].manageable, after.ports[a].config["mode"]), ([b, c], True, "trunk"))
        self.assertEqual(sorted(self.undo(service, path, after).bundles[1].ports), [a, b])

    def test_phone_and_edge_settings_are_cleared_and_come_back(self):
        service, first = self.open(); names = [GI + "1", GI + "2"]
        self.apply(service, {"ports": []}) if first.bundles else None
        service.apply(service.preview(ChangeSet({GI + "1": {"portfast": "enabled"}}))); before = service.known
        made, path, _ = self.apply(service, {"ports": names, **TRUNK})
        self.assertEqual([made.ports[GI + "1"].config[k] for k in ("voice_vlan", "portfast")], [0, "default"])
        self.assertEqual(self.picture(self.undo(service, path, made)), self.picture(before))

    def test_what_cannot_be_bundled_is_refused_before_anything_is_sent(self):
        service, device = self.open(); a, b = FAMILIES["cisco_ios"]; te = "TenGigabitEthernet1/1/1"
        for changes, reason in ((ChangeSet(bundles={1: {"ports": [a], **TRUNK}}), "at least two"), (ChangeSet(bundles={1: {"ports": [a, te], **TRUNK}}), "same kind"), (ChangeSet({a: {"speed": "100"}}, bundles={1: {"ports": [a, b], **TRUNK}}), "same speed"),
                                (ChangeSet(bundles={1: {"ports": [a, b], **TRUNK}, 2: {"ports": [a, GI + "23"], **TRUNK}}), "only one bundle"), (ChangeSet(bundles={1: {"ports": [a, b], **TRUNK, "native_vlan": 77}}), "VLAN 77 must exist"),
                                (ChangeSet({a: {"mode": "access"}}, bundles={1: {"ports": [a, b], **TRUNK}}), "uses the bundle's VLANs"), (ChangeSet(bundles={1: {"ports": [GI + str(n) for n in range(5, 14)], **TRUNK}}), "at most 8"),
                                (ChangeSet(bundles={1: {"ports": []}}), "no ports"), (ChangeSet(bundles={1: {"ports": [a, b]}}), "access or trunk"), (ChangeSet(bundles={1: {"ports": [a, "x; reload"], **TRUNK}}), "not a port")):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason): service.preview(changes)
        self.assertFalse(device.bundles)
        for ident in ("aruba_cx", "hp_procurve"):
            other, found = self.open(ident)
            with self.assertRaisesRegex(ValueError, "cannot be set up here yet"): other.preview(ChangeSet(bundles={1: {"ports": list(found.ports)[:2], **TRUNK}}))

    def test_members_stay_locked_and_free_numbers_are_found(self):
        service, _ = self.open(); a, b = FAMILIES["cisco_ios"]
        device, _, _ = self.apply(service, {"ports": [a, b], **TRUNK})
        with self.assertRaisesRegex(ValueError, "standalone"): service.preview(ChangeSet({a: {"access_vlan": 20}}))
        with self.assertRaisesRegex(ValueError, "already in a bundle"): service.preview(ChangeSet(bundles={2: {"ports": [a, GI + "23"], **TRUNK}}))
        self.assertEqual((next_number(device, ChangeSet()), next_number(device, ChangeSet(bundles={2: {}}))), (2, 3))

    def test_a_routed_or_paired_bundle_is_view_only(self):
        for ident, extra in (("cisco_ios", "no switchport"), ("cisco_nxos", "vpc peer-link"), ("arista_eos", "mlag 5")):
            service, _ = self.open(ident); names = FAMILIES[ident]
            self.apply(service, {"ports": names, **TRUNK}); real = service.transport.command
            def command(text, real=real, extra=extra):
                import re
                return re.sub(r"(?im)^(interface port-channel1)$", r"\1\n " + extra, real(text))
            service.transport.command = command
            self.assertFalse(service.discover().bundles[1].manageable, ident)
            with self.assertRaisesRegex(ValueError, "only be viewed"): service.preview(ChangeSet(bundles={1: {"allowed_vlans": "10"}}))

    def test_members_without_a_bundle_section_do_not_break_reading(self):
        device = Service(Stack(), self.store).connect()
        self.assertEqual(device.bundles, {}); self.assertTrue(any("bundle" in p.metadata for p in device.ports.values()))

    def test_the_change_is_refused_if_the_bundle_moved_after_review(self):
        service, _ = self.open(); self.apply(service, {"ports": FAMILIES["cisco_ios"], **TRUNK})
        plan = service.preview(ChangeSet(bundles={1: {"allowed_vlans": "20"}}))
        for command in ("interface Port-channel1", "switchport trunk allowed vlan 30", "end"): service.transport.command(command)
        with self.assertRaisesRegex(RuntimeError, "changed since preview"): service.apply(plan)

    def test_warnings(self):
        service, device = self.open(); changes = ChangeSet(bundles={1: {"ports": FAMILIES["cisco_ios"], **TRUNK}})
        self.assertTrue(any("Both ends" in r for r in risks(device, changes)))
        device, path, _ = service.apply(service.preview(changes))
        self.assertEqual(possible(path), "")
        self.assertTrue(any("form a loop" in r for r in risks(device, ChangeSet(bundles={1: {"ports": []}}))))
        self.assertEqual(touched(device, ChangeSet(bundles={1: {"allowed_vlans": "10"}})), FAMILIES["cisco_ios"])


class BundleWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def test_dialog_and_window(self):
        with tempfile.TemporaryDirectory() as folder:
            window = Window(Store(folder), allow_simulation=True); window.resize(1280, 900); window.show()
            window.service = Service(demo_transport("cisco_ios"), window.store, driver_id="cisco_ios")
            window.device = window.service.connect(); window.render_ports()
            names = FAMILIES["cisco_ios"]
            def select(*wanted):
                for i in range(window.ports.count()): item = window.ports.item(i); item.setSelected(item.data(0x100) in wanted)
                window.selection_changed()
            select(names[0]); self.assertFalse(window.bundle_button.isEnabled())
            select(*names); self.assertTrue(window.bundle_button.isEnabled())
            editor = BundleEditor(window.device, 1, names, window.changes, window)
            editor.mode.setCurrentIndex(1); editor.native.setText("1"); editor.allowed.setText("ten")
            editor.stage.click(); self.assertIsNone(editor.result_changes); self.assertFalse(editor.error.isHidden())
            editor.allowed.setText("10, 20"); editor.show(); self.app.processEvents(); editor.grab().save("../test-artifacts/bundle-dialog.png" if os.path.basename(os.getcwd()) == "tests" else "test-artifacts/bundle-dialog.png")
            editor.stage.click()
            self.assertEqual(editor.result_changes.bundles, {1: {"ports": names, **TRUNK}})
            window.changes = editor.result_changes; window.render_ports()
            self.assertIn("1 bundle", window.pending.text()); self.assertIn("New bundle 1", window.details.toPlainText())
            again = BundleEditor(window.device, 1, names, window.changes, window); again.split.click(); self.assertFalse(again.result_changes)
            window.device, _, _ = window.service.apply(window.service.preview(window.changes)); window.changes = ChangeSet(); window.render_ports(); select(names[0])
            self.assertEqual(window.bundle_button.text(), "Edit bundle…"); self.assertIn("Port-channel1", window.details.toPlainText())
            self.app.processEvents(); window.grab().save("../test-artifacts/bundle-window.png" if os.path.basename(os.getcwd()) == "tests" else "test-artifacts/bundle-window.png")
            editor = BundleEditor(window.device, 1, [names[0]], window.changes, window); editor.split.click()
            self.assertEqual(editor.result_changes.bundles, {1: {"ports": []}})
            window.close()


if __name__ == "__main__": unittest.main()

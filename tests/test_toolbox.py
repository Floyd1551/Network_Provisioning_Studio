"""Finding and testing, replacing a switch, and rescuing a locked one, on simulated switches."""
import os
import tempfile
import time
import unittest
from unittest import mock
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from switch_configurator import port_tests as tests
from switch_configurator.app import Window
from switch_configurator.binder import record
from switch_configurator.model import ChangeSet
from switch_configurator.port_tests_ui import PortTestDialog
from switch_configurator.replace import basics, build, cable_list, match, sources
from switch_configurator.replace_ui import ReplaceDialog
from switch_configurator.rescue import Rescue
from switch_configurator.rescue_demo import LockedSwitch
from switch_configurator.rescue_ui import RescueDialog
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import DemoTransport, SerialTransport
from switch_configurator.vendor_demo import demo_transport

GI, TE = "GigabitEthernet1/0/", "TenGigabitEthernet1/1/"
OLD = """                                High Alarm  High Warn  Low Warn   Low Alarm
           Optical             Threshold   Threshold  Threshold  Threshold
           Receive Power
Port       (dBm)              (dBm)       (dBm)      (dBm)      (dBm)
-------    -----------------  ----------  ---------  ---------  ---------
Gi1/0/7    -12.2                -2.0        -3.0       -31.0      -32.2
Gi2/0/7    -33.0 --             -2.0        -3.0       -31.0      -32.2
Gi3/0/7    -5.0                  0.0         0.0         0.0        0.0
Twe1/0/24  N/A   -2.0            3.5         0.5       -14.1      -18.4
Fo1/1/1    2     -15.1-          3.5         0.5       -14.1      -18.4
Gi4/0/7    N/A                  -2.0        -3.0       -31.0      -32.2
"""


def app(): return QApplication.instance() or QApplication([])


def spin(until, seconds=20):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end: app().processEvents(); time.sleep(0.01)
    if not until(): raise AssertionError("Timed out")


class Base(unittest.TestCase):
    def setUp(self):
        app(); folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(folder.cleanup); self.store = Store(folder.name)

    def open(self, demo=None, driver="cisco_ios"):
        self.demo = demo or DemoTransport(); self.service = Service(self.demo, self.store, driver_id=driver); self.service.connect(); return self.service.discover_all()


class TestingTests(Base):
    def test_transceiver_tables(self):
        found = tests.read_optics(OLD); got = {k: (r[0].value, r[0].lane, r[0].level) for k, r in found.items()}
        self.assertEqual(got["GigabitEthernet1/0/7"], (-12.2, "", "good")); self.assertEqual(got["GigabitEthernet2/0/7"], (-33.0, "", "bad"))
        self.assertEqual(got["GigabitEthernet3/0/7"][2], "unknown"); self.assertEqual(got["Twe1/0/24"], (-2.0, "", "good"))
        self.assertEqual(got["FortyGigabitEthernet1/1/1"], (-15.1, "2", "watch")); self.assertEqual(got["GigabitEthernet4/0/7"], (None, "", "unknown"))

    def test_modules_are_judged_and_a_loss_of_light_is_noticed(self):
        device = self.open(); found = {m.port: (m, r) for m, _, r in tests.read_modules(self.service, device)}
        self.assertEqual({p[-1]: r.level for p, (_, r) in found.items()}, {"1": "watch", "2": "good", "3": "watch", "4": "good"})
        self.assertIn("No usable light", found[TE + "1"][1].lines[0]); self.assertIn("too weak", found[TE + "3"][1].lines[0]); self.assertEqual(found[TE + "2"][0].serial, "SFP2000")
        self.demo.light = (-40.0, -7.4, -10.6, -2.1)
        result = {m.port: r for m, _, r in tests.read_modules(self.service, device)}[TE + "2"]
        self.assertEqual(result.level, "watch"); self.assertIn("5.0 dB less light", result.lines[0])

    def test_a_silent_module_is_not_called_healthy(self): self.assertEqual(tests.judge_module(tests.Module("x"), "connected").level, "unknown")

    def test_a_module_the_switch_does_not_recognize(self):
        # As a Catalyst 3750-X shows it.
        status = "Port      Name               Status       Vlan       Duplex  Speed Type\nGi1/1/1                      err-disabled 1            auto   auto unknown\nGi1/1/2                      err-disabled 1            auto   auto Not Present\nTe1/1/2                      notconnect   1            full    10G SFP-10GBase-SR"
        found = tests.modules(status, 'NAME: "TenGigabitEthernet1/1/2", DESCR: "SFP-10GBase-SR"\nPID: SFP-10G-SR          , VID: V03  , SN: ABC', "")
        self.assertEqual(list(found), ["GigabitEthernet1/1/1", TE + "2"]); self.assertEqual(found[TE + "2"].serial, "ABC")
        self.assertIn("does not recognize", tests.judge_module(found["GigabitEthernet1/1/1"], "err-disabled").lines[0])
        device = self.open(); device.evidence["show interfaces status"] = status; device.ports["GigabitEthernet1/1/1"] = device.ports[GI + "1"]
        self.assertIn("copper", tests.no_cable_test(device, "GigabitEthernet1/1/1"))

    def test_port(self):
        device = self.open()
        self.assertEqual(tests.test_port(self.service, device, GI + "1").level, "good"); bad = tests.test_port(self.service, device, GI + "7")
        self.assertEqual(bad.level, "bad"); self.assertIn("12 damaged frames", bad.lines[0]); self.assertIn("BPDU", tests.test_port(self.service, device, GI + "15").lines[0])
        self.assertIn("SFP module", " ".join(tests.test_port(self.service, device, TE + "3").lines))
        with self.assertRaises(ValueError): tests.test_port(self.service, device, "Gi9 ; reload")

    def test_cable(self):
        device = self.open(); level = lambda n: tests.test_cable(self.service, device, GI + n)[1]
        self.assertEqual(level("1").level, "good"); self.assertEqual(level("6").level, "bad"); self.assertIn("Pair B", level("6").lines[0]); self.assertIn("All wires end about 12 meters", level("10").lines[0])
        with self.assertRaisesRegex(ValueError, "copper"): tests.test_cable(self.service, device, TE + "1")

    def test_find(self):
        device = self.open(); find = lambda text: tests.find_device(self.service, device, text, lambda a: "")
        self.assertIn(TE + "1", find("dist-01")); self.assertIn(GI + "4", find("00:aa:bb:00:00:03")); self.assertIn("00aa.bb00.0003) is on " + GI + "4", find("10.0.10.77"))
        with self.assertRaisesRegex(ValueError, "Neither"): find("10.0.10.78")
        with self.assertRaisesRegex(ValueError, "Nothing called"): find("nowhere")

    def test_watching_names_the_port(self):
        for driver in ("cisco_ios", "arista_eos"):
            device = self.open(None if driver == "cisco_ios" else demo_transport(driver), driver); seen = []; real = tests.states; reads = []
            first = next(n for n, p in device.ports.items() if p.status == "connected")
            def states(*args): reads.append(1); return real(*args) | ({first: "notconnect"} if len(reads) == 2 else {})
            with mock.patch.object(tests, "states", states): tests.watch(self.service, device, lambda *x: seen.append(x), lambda: len(reads) >= 3, 0)
            self.assertEqual(seen, [("", True), (first, False), (first, True)])

    def test_dialog(self):
        device = self.open(); d = PortTestDialog(self.service, device, GI + "6"); d.show()
        d.sfp_button.click(); spin(lambda: d.task is None); self.assertEqual(d.table.rowCount(), 4); self.assertIn("Light received", d.module.toPlainText())
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as asked: d.cable_button.click(); self.assertIsNone(d.task); self.assertIn("test cable-diagnostics", asked.call_args[0][2])
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes): d.cable_button.click()
        spin(lambda: d.task is None); self.assertIn("Pair B", d.report.toPlainText())
        d.watch_button.click(); spin(lambda: d.status.text().startswith("Watching")); d.reject(); spin(lambda: d.task is None); self.assertFalse(d.isVisible())


class ReplaceTests(Base):
    def old(self):
        device = self.open()
        self.service.apply(self.service.preview(ChangeSet(bundles={1: dict(ports=[GI + "21", GI + "22"], mode="trunk", native_vlan=1, allowed_vlans="10,20")})))
        device = self.service.discover_all(); self.store.remember(record(device) | {"serials": ["OLD1"]}); return self.store.records()[0]

    def test_same_brand(self):
        old = self.old(); new = self.open(DemoTransport(new=True)); self.assertEqual([r["name"] for r in sources(self.store, new)], ["LAB-ACCESS-01"])
        mapping = match(old, new); self.assertEqual(mapping[GI + "7"], GI + "7"); changes, notes = build(old, new, mapping)
        self.assertEqual(changes.vlans, {10: "STAFF", 20: "VOICE", 30: "SECURITY", 99: "MANAGEMENT"}); self.assertEqual(changes.ports[GI + "1"]["voice_vlan"], 20); self.assertFalse(changes.ports[GI + "18"]["enabled"])
        self.assertEqual(changes.bundles[1]["ports"], [GI + "21", GI + "22"])
        after, _, _ = self.service.apply(self.service.preview(changes))
        for name, port in after.ports.items():
            before = next(p for p in old["ports"] if p["name"] == name)["config"]
            keys = ("description", "enabled", "mode", "voice_vlan", "native_vlan" if before["mode"] == "trunk" else "access_vlan")
            self.assertEqual({k: port.config[k] for k in keys}, {k: before[k] for k in keys}, name)
        self.assertIn(("Gi1/0/1", "Gi1/0/1", "SEP001122334455"), cable_list(old, new, mapping))

    def test_every_other_brand_gets_a_valid_plan(self):
        old = self.old()
        for driver in ("cisco_nxos", "arista_eos", "aruba_cx", "juniper_junos", "extreme_exos", "dell_os10", "tplink_jetstream"):
            with self.subTest(driver):
                new = self.open(demo_transport(driver), driver); mapping = match(old, new); changes, notes = build(old, new, mapping)
                self.assertEqual(len(set(mapping.values())), len(mapping)); self.assertTrue(changes.vlans or notes)
                if changes: self.assertTrue(self.service.preview(changes).commands)
                lost = [n for n in ("GigabitEthernet1/0/24",) if n not in mapping]
                if lost: self.assertIn("found no place", notes[0])

    def test_two_cables_cannot_share_a_port(self):
        old = self.old(); new = self.open(DemoTransport(new=True))
        with self.assertRaisesRegex(ValueError, "same new port"): build(old, new, {GI + "1": GI + "1", GI + "2": GI + "1"})
        d = ReplaceDialog(new, [old]); d.boxes[GI + "1"].setCurrentIndex(d.boxes[GI + "2"].currentIndex()); self.assertFalse(d.stage_button.isEnabled()); self.assertIn("Gi1/0/7", d.list_html())

    def test_the_old_switch_is_kept_when_its_successor_takes_its_name(self):
        old = self.old(); self.store.remember(old | {"serials": ["NEW1"], "ports": []})
        self.assertEqual([r["serials"] for r in self.store.setting("former")], [["OLD1"]])

    def test_what_stays_behind_is_named_without_its_content(self):
        found = basics("hostname x\nusername bob secret 5 abc\nip route 0.0.0.0 0.0.0.0 10.0.0.1\ninterface Vlan1\n no ip address\ninterface Vlan10\n ip address 10.0.0.2 255.255.255.0\nsnmp-server community hush RO\nend")
        self.assertEqual((found["vlan"], found["gateway"]), (10, "10.0.0.1")); self.assertEqual(found["left"], ["static routes", "logins and passwords", "monitoring (SNMP)"])


class RescueTests(Base):
    def rescue(self, keep=True, **kind):
        self.switch = LockedSwitch(**kind); t = SerialTransport("COM9", 9600, timeout=2); t.serial, t.boot_quiet = self.switch, 0.01; self.said = []
        return Rescue(t, keep, self.said.append)

    def test_settings_come_back_with_a_new_login(self):
        r = self.rescue(); original = self.switch.files["config.text"]; self.assertEqual(r.wait(), "loader"); r.start(); self.assertEqual(r.cannot_restore(), "")
        plan = r.plan("floyd", "new-Secret-1"); self.assertNotIn("new-Secret-1", "\n".join(plan.shown)); self.assertIn("interface Vlan10", plan.commands); r.restore(plan)
        self.assertEqual(self.switch.files["config.text.old"], original); self.assertIn("username floyd", self.switch.files["config.text"]); self.assertIn("hostname OLD-CORE", self.switch.files["config.text"])
        for secret in ("new-Secret-1", "forgotten-9"): self.assertNotIn(secret, "\n".join(self.said))

    def test_start_fresh_deletes_nothing(self):
        r = self.rescue(False); r.wait(); r.start(); self.assertLessEqual({"config.text.old", "vlan.dat.old"}, set(self.switch.files)); self.assertNotIn("config.text", self.switch.files); self.assertFalse([s for s in self.switch.sent if "del" in s or "erase" in s])

    def test_an_earlier_rescue_is_not_overwritten(self):
        r = self.rescue(); self.switch.files["config.text.old"] = "older"; r.wait(); r.start(); self.assertEqual(r.saved_as, "config.text.old2"); self.assertEqual(self.switch.files["config.text.old"], "older")

    def test_a_missed_button_is_explained(self):
        r = self.rescue(missed=True); self.assertEqual(r.wait(), "loader"); self.assertIn("is running", self.said[0])
        r = self.rescue(missed=True)
        with mock.patch("switch_configurator.rescue.time.monotonic", side_effect=iter(range(0, 1000, 6))): r.wait()
        self.assertIn("started normally", self.said[0])

    def test_own_login_rules_are_not_brought_back(self):
        r = self.rescue(aaa=True); r.wait(); r.start(); self.assertIn("aaa new-model", r.cannot_restore())
        with self.assertRaises(ValueError): r.plan("floyd", "new-Secret-1")

    def test_another_console_speed_is_not_brought_back(self):
        r = self.rescue(); self.switch.files["config.text"] = self.switch.files["config.text"].replace("line con 0\n", "line con 0\n speed 115200\n"); r.wait(); r.start(); self.assertIn("speed of the console", r.cannot_restore())

    def test_recovery_turned_off(self):
        r = self.rescue(recovery=False); self.assertEqual(r.wait(), "disabled"); self.assertIn("config.text", self.switch.files); self.assertNotIn("y", self.switch.sent)
        r.accept_erase(); r.start(); self.assertNotIn("config.text", self.switch.files)

    def test_a_failed_rename_stops_everything(self):
        r = self.rescue(); real = self.switch.respond; self.switch.respond = lambda line: "switch: " if line.startswith("rename") else real(line); r.wait()
        with self.assertRaisesRegex(RuntimeError, "did not rename"): r.start()
        self.assertNotIn("boot", self.switch.sent)

    def test_nothing_is_saved_when_the_login_is_missing(self):
        r = self.rescue(); r.wait(); r.start(); real = self.switch.old.command; self.switch.old.command = lambda c: "" if c.startswith("username") else real(c)
        with self.assertRaisesRegex(RuntimeError, "config.text.old"): r.restore(r.plan("floyd", "new-Secret-1"))
        self.assertNotIn("write memory", self.switch.sent)

    def dialog(self, **kind):
        self.switch = LockedSwitch(**kind)
        def make(port): t = SerialTransport("x", 9600, timeout=2); t.serial, t.boot_quiet = self.switch, 0.01; return t
        d = RescueDialog([("Demo", None)], make); d.show(); self.assertFalse(d.next.isEnabled()); d.owner.setChecked(True); return d

    def test_dialog(self):
        d = self.dialog(); d.next.click(); spin(lambda: d.pages.currentIndex() == 2); d.username.setText("floyd"); d.password.setText("new-Secret-1"); d.next.click(); self.assertIn("not the same", d.error.text())
        d.again.setText("new-Secret-1")
        with mock.patch("switch_configurator.rescue_ui.ReviewDialog.exec", return_value=QDialog.DialogCode.Accepted): d.next.click()
        spin(lambda: d.pages.currentIndex() == 3); self.assertIn("yours again", d.done_title.text())

    def test_dialog_does_not_erase_without_a_yes(self):
        d = self.dialog(recovery=False)
        with mock.patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.No): d.next.click(); spin(lambda: d.pages.currentIndex() == 3)
        self.assertEqual(self.switch.sent[-1], "n"); self.assertIn("config.text", self.switch.files)


class WindowTests(Base):
    def test_replacing_from_the_window(self):
        old = self.open(); self.store.remember(record(old) | {"serials": ["OLD1"], "address": "10.0.0.2/24"})
        w = Window(self.store, allow_simulation=True); w.show(); self.addCleanup(w.close); self.open(DemoTransport(new=True)); w.service = self.service; w.discovered(self.service.discover_all())
        self.assertEqual([a.text() for a in w.tools_button.menu().actions()], ["Health check…", "Find and test…", "Replace a switch…"])
        with mock.patch.object(ReplaceDialog, "exec", return_value=QDialog.DialogCode.Accepted): w.replace_action.trigger()
        self.assertTrue(w.changes.ports); self.assertEqual((w.successor[1].hostname, w.successor[1].address), ("LAB-ACCESS-01", "10.0.0.2/24"))


    def test_first_time_setup_is_filled_in(self):
        self.test_replacing_from_the_window(); w = next(x for x in app().topLevelWidgets() if isinstance(x, Window) and x.successor)
        w.changes = ChangeSet()
        with mock.patch("switch_configurator.app.SetupDialog") as made: made.return_value.exec.return_value = QDialog.DialogCode.Rejected; w.first_setup()
        self.assertEqual(made.call_args[0][1].hostname, "LAB-ACCESS-01")

    def test_find_and_rescue_open_from_the_window(self):
        w = Window(self.store, allow_simulation=True); w.show(); self.addCleanup(w.close); device = self.open(); w.service = self.service; w.discovered(device); w.ports.item(6).setSelected(True); seen = []
        with mock.patch.object(PortTestDialog, "exec", lambda d: seen.append((d.port.currentData(), w.busy))): w.test_button.click()
        self.assertEqual(seen, [(GI + "7", True)]); self.assertFalse(w.busy); self.assertTrue(w.device)
        def run(d):
            d.port.setCurrentIndex(d.port.count() - 1); d.fresh.setChecked(True); d.owner.setChecked(True); d.next.click(); spin(lambda: d.pages.currentIndex() == 3); seen.append(d.done_title.text())
        w.disconnected("done")
        with mock.patch.object(RescueDialog, "exec", run): w.start_page.rescue.click()
        self.assertEqual(seen[-1], "The switch is open"); self.assertFalse(w.busy)


if __name__ == "__main__": unittest.main()

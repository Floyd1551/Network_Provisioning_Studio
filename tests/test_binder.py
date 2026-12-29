"""The site binder: contents, files, and keeping it current."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from switch_configurator.app import Window
from switch_configurator.binder import SECTIONS, build, cables, record, serials
from switch_configurator.binder_ui import BinderDialog, chosen, keep_current, write
from switch_configurator.changelog import describe
from switch_configurator.health import check
from switch_configurator.model import ChangeSet
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.topology import Network, merge
from switch_configurator.transport import DemoTransport
from switch_configurator.vendor_demo import demo_transport

GI = "GigabitEthernet1/0/"


class BinderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.folder = Path(folder.name); self.store = Store(folder.name)
        self.service = Service(DemoTransport(), self.store); self.service.connect(); self.device = self.service.discover_all()

    def test_contents(self):
        network = Network(); merge(network, self.device)
        self.device.running += "\nenable secret 5 TOPSECRET\n"; self.device.ports[GI + "3"].config["description"] = "<b>Desk</b>"
        self.service.apply(self.service.preview(ChangeSet({GI + "5": {"access_vlan": 30, "enabled": False}}, {40: "GUEST"})))
        kept = record(self.device, check(self.device).findings); self.store.remember(kept); self.store.remember(kept)
        self.assertEqual(len(self.store.records()), 1); self.assertNotIn("TOPSECRET", json.dumps(kept))
        html = build("Home <lab>", network, self.store.records(), self.store.history(), SECTIONS)
        for text in ("Home &lt;lab&gt;", "LAB-ACCESS-01", "SIMULATED", "Port map", "&lt;b&gt;Desk&lt;/b&gt;", "DIST-01", "Cable labels", "VLAN 40 GUEST created.", "VLAN changed from 10 to 30; turned off", "Health check"): self.assertIn(text, html)
        self.assertNotIn("<b>Desk</b>", html)
        self.assertNotIn("Health check</h2>", build("x", network, self.store.records(), [], ["ports"]))
        self.assertIn("Nothing has been read yet", build("x", Network(), [], [], SECTIONS))

    def test_labels_have_both_ends_once(self):
        network = Network(); merge(network, self.device); found = cables(network, [record(self.device)])
        self.assertEqual(sum("DIST-01" in (a, b) for a, _, b, _ in found), 1); self.assertIn(("LAB-ACCESS-01", "Te1/1/1", "DIST-01", "Te1/0/1"), found)

    def test_every_brand_and_kind_of_device_can_be_recorded(self):
        from switch_configurator.vendors import DRIVERS
        records = []
        for ident in DRIVERS:
            service = Service(demo_transport(ident), self.store, driver_id=ident); service.connect(); records.append(json.loads(json.dumps(record(service.discover_all()))))
        write(build("All", Network(), records, [], SECTIONS), self.folder / "all.pdf"); self.assertTrue((self.folder / "all.pdf").read_bytes().startswith(b"%PDF"))
        class Bare: hostname = "UPS-1"
        self.assertEqual(record(Bare())["ports"], [])

    def test_serial_numbers(self):
        class D: evidence = {"show version": "System serial number            : FDO1234X0AB\nTop Assembly Part Number : 800-1", "x": "Serial number of nothing"}
        self.assertEqual(serials(D()), ["FDO1234X0AB"])

    def test_history_in_words(self):
        path = self.service.apply(self.service.preview(ChangeSet({GI + "5": {"description": "Till"}, GI + "6": {"poe": "never"}}, bundles={1: {"ports": [GI + "21", GI + "22"], "mode": "access", "access_vlan": 10}}, system={"http": True})))[1]
        self.assertEqual(describe(path), ["Bundle 1 made from Gi1/0/21, Gi1/0/22.", "Web page without encryption: turned off.", "Gi1/0/5: Description changed from Desk 05 to Till.", "Gi1/0/6: Power (PoE) changed from Auto to Never."])
        self.assertIn("only part", describe(path, "failed / possibly partial")[0]); self.assertEqual(describe(path, "saved to startup"), ["Settings written to memory."])
        self.assertIn("backup folder", describe(self.folder / "gone")[0])
        (self.folder / "intent.json").write_text('{"ports": [1, 2], "vlans": {}}'); self.assertIn("backup folder", describe(self.folder)[0])

    def test_kept_up_to_date(self):
        window = Window(self.store, allow_simulation=True); self.addCleanup(window.close); page = window.topology
        page.see(self.device); window.document(self.device); self.app.processEvents()
        dialog = BinderDialog(self.store, page); self.assertEqual(dialog.devices.count(), 1); dialog.auto.setChecked(True)
        path = self.folder / "binder.html"; dialog.store_to(path); first = path.read_text(encoding="utf-8"); self.assertIn("data:image/png", first)
        self.device.ports[GI + "7"].config["description"] = "New printer"; window.document(self.device); self.app.processEvents()
        self.assertIn("New printer", path.read_text(encoding="utf-8"))
        with patch("switch_configurator.binder_ui.os.replace", side_effect=PermissionError): self.assertIn("open in another program", keep_current(self.store, page))
        self.assertIn("New printer", path.read_text(encoding="utf-8")); self.assertFalse(list(self.folder.glob("*.part")))
        page.plans["Other"] = Network(); page.name = "Other"; page.rebuild(); self.assertEqual(keep_current(self.store, page), ""); self.assertEqual(page.name, "Other"); self.assertIn("data:image/png", path.read_text(encoding="utf-8"))
        self.assertEqual(chosen(self.store, page, "My network", [["LAB-ACCESS-01", self.device.model]]), [])
        del page.plans["My network"]; self.assertIn("no longer", keep_current(self.store, page)); self.assertEqual(keep_current(self.store, page), "")


if __name__ == "__main__": unittest.main()

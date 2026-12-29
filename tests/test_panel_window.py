import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from switch_configurator.app import STYLE, Window
from switch_configurator.connected import attach
from switch_configurator.panel import JACK, NAME
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.vendor_demo import demo_transport
from switch_configurator.vendors import DRIVERS
from fake_stack import Stack

GI = "GigabitEthernet1/0/"


class PanelWindowTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        if self.app.styleSheet() != STYLE: self.app.setStyle("Fusion"); self.app.setStyleSheet(STYLE)
        self.folder = tempfile.TemporaryDirectory()
        self.stack = Stack()
        self.window = Window(Store(self.folder.name), allow_simulation=True); self.window.show()

    def tearDown(self):
        self.window.close(); self.until(lambda: not self.window.isVisible()); self.window.deleteLater(); self.folder.cleanup()

    def until(self, condition, seconds=10):
        end = time.monotonic() + seconds
        while not condition() and time.monotonic() < end: self.app.processEvents(); time.sleep(.003)
        self.assertTrue(condition())

    def start(self):
        with patch("switch_configurator.app.DemoTransport", return_value=self.stack): self.window.connect_device()

    def connect(self):
        self.start(); self.until(lambda: not self.window.busy); self.app.processEvents()

    def item(self, name):
        ports = self.window.ports
        return next(ports.item(i) for i in range(ports.count()) if ports.item(i).data(NAME) == name)

    def rect(self, name): return self.window.ports.visualItemRect(self.item(name))
    def click(self, name, modifier=Qt.KeyboardModifier.NoModifier):
        self.window.ports.scrollTo(self.window.ports.indexFromItem(self.item(name)))
        QTest.mouseClick(self.window.ports.viewport(), Qt.MouseButton.LeftButton, modifier, self.rect(name).center())
    def chosen(self): return sorted(int(i.data(NAME).split("/")[-1]) for i in self.window.ports.selectedItems())

    def test_panel_positions_and_no_overlap(self):
        self.connect()
        one, two, three = (self.rect(GI + str(n)) for n in (1, 2, 3))
        self.assertTrue(one.left() == two.left() and two.top() > one.top() and three.left() > one.left() and three.top() == one.top())
        self.assertGreater(self.rect("TenGigabitEthernet1/1/1").left(), self.rect(GI + "48").right())
        self.assertGreater(self.rect("GigabitEthernet2/0/1").top(), two.bottom())
        rects = self.window.ports.rects
        self.assertEqual(len(rects), 108)
        self.assertFalse(any(a.intersects(b) for i, a in enumerate(rects) for b in rects[:i]))

    def test_shift_takes_the_numeric_range_and_ctrl_adds(self):
        self.connect()
        self.click(GI + "1"); self.click(GI + "5", Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.chosen(), [1, 2, 3, 4, 5])
        self.click(GI + "9", Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.chosen(), [1, 2, 3, 4, 5, 9])
        self.click(GI + "7"); self.assertEqual(self.chosen(), [7])

    def test_dragging_a_box_and_arrow_keys(self):
        self.connect()
        view, first, last = self.window.ports.viewport(), self.rect(GI + "2"), self.rect(GI + "6")
        start = QPoint(first.left() - 4, first.bottom() + 5)
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        for point in (first.center(), last.center()): QTest.mouseMove(view, point); self.app.processEvents()
        self.assertEqual(self.chosen(), [2, 4, 6])
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, last.center())
        self.assertIsNone(self.window.ports.band)
        self.click(GI + "1")
        QTest.keyClick(self.window.ports, Qt.Key.Key_Down); self.assertEqual(self.chosen(), [2])
        QTest.keyClick(self.window.ports, Qt.Key.Key_Right); self.assertEqual(self.chosen(), [4])

    def test_filter_dims_deselects_and_finds_addresses(self):
        self.connect()
        self.click(GI + "1"); before = self.rect(GI + "3")
        self.window.search.setText("ap-lobby")
        self.assertEqual(self.window.ports.count(), 108); self.assertEqual(self.rect(GI + "3"), before)
        self.assertEqual(self.chosen(), [])
        self.window.ports.selectAll(); self.assertEqual(self.chosen(), [3])
        for text in ("00aa.bb00.0002", "00:AA:BB:00:00:02", "00-aa-bb-00-00-02"):
            self.window.search.setText(text); self.window.ports.selectAll()
            self.assertEqual(self.chosen(), [3], text)

    def test_filter_brings_a_match_into_view_and_shift_skips_dimmed_ports(self):
        self.window.resize(1100, 740); self.connect()
        self.window.search.setText("core-01")
        self.assertTrue(self.window.ports.viewport().rect().contains(self.rect("TenGigabitEthernet1/1/1")))
        self.window.search.setText("gi1/0/1")
        self.click(GI + "1"); self.click(GI + "12", Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.chosen(), [1, 10, 11, 12])
        self.window.search.clear(); self.assertEqual(self.chosen(), [1, 10, 11, 12])

    def test_48_port_stack_fits_the_default_window(self):
        self.connect()
        self.assertEqual(self.window.ports.horizontalScrollBar().maximum(), 0)

    def test_grouped_views_have_headings_and_every_port(self):
        self.connect()
        for view in (1, 2):
            self.window.view.setCurrentIndex(view)
            self.assertEqual(self.window.ports.count(), 108)
            self.assertFalse(any(a.intersects(b) for i, a in enumerate(self.window.ports.rects) for b in self.window.ports.rects[:i]))
        self.window.view.setCurrentIndex(1)
        self.assertEqual([h[1] for h in self.window.ports.headings], ["Trunks", "VLAN 1", "VLAN 10", "VLAN 20", "VLAN 110"])

    def test_grouped_views_can_be_rebuilt_with_a_port_selected(self):
        # Screen readers make Qt lay the list out while it is still being filled.
        self.connect(); errors = []
        self.addCleanup(QAccessible.setActive, QAccessible.isActive()); QAccessible.setActive(True)
        with patch("sys.excepthook", lambda *error: errors.append(error[1])):
            for view in (1, 2, 1, 0):
                self.window.view.setCurrentIndex(view); self.app.processEvents()
                self.item(GI + "1").setSelected(True); self.app.processEvents()
                self.window.render_ports(); self.app.processEvents()
                self.assertEqual(self.chosen(), [1])
        self.assertEqual(errors, [])

    def test_inspector_shows_what_is_connected(self):
        self.connect()
        self.click(GI + "2"); text = self.window.details.toPlainText()
        for part in ("SEP001122334455", "Cisco IP Phone 8841", "10.0.20.11", "00aa.bb00.0001"): self.assertIn(part, text)
        self.click("TenGigabitEthernet1/1/1"); text = self.window.details.toPlainText()
        for part in ("CORE-01", "Learned addresses: 60", "via Po1", "and 36 more"): self.assertIn(part, text)
        self.assertTrue(self.item(GI + "2").data(JACK)["neighbor"])
        self.assertIn("4 neighbors", self.window.chassis.text())

    def test_panel_can_be_browsed_but_not_edited_while_neighbors_are_read(self):
        gate = threading.Event()
        self.stack.hook = lambda command: gate.wait(10) if command == "show cdp neighbors detail" else None
        self.start()
        try:
            self.until(lambda: self.window.reading)
            self.assertTrue(self.window.busy); self.assertTrue(self.window.ports.isEnabled())
            self.click(GI + "1"); self.assertEqual(self.chosen(), [1])
            self.assertIn("not read", self.window.details.toPlainText())
            self.assertFalse(self.window.configure_button.isEnabled()); self.assertFalse(self.window.wizard_button.isEnabled())
        finally: gate.set()
        self.until(lambda: not self.window.busy)
        self.assertEqual(self.chosen(), [1]); self.assertTrue(self.window.configure_button.isEnabled())

    def test_neighbor_failure_keeps_the_session(self):
        def fail(command):
            if command == "show cdp neighbors detail": raise TimeoutError("slow")
        self.stack.hook = fail; self.stack.alive = lambda: True
        self.connect()
        self.assertIsNotNone(self.window.device); self.assertTrue(self.window.configure_button is not None)
        self.assertIn("incomplete: slow", self.window.connection_activity.text.text())

    def test_console_lost_while_reading_ends_the_session_without_a_popup(self):
        def fail(command):
            if command == "show cdp neighbors detail": raise OSError("gone")
        self.stack.hook = fail; self.stack.alive = lambda: False
        self.connect()
        self.assertIsNone(self.window.device); self.assertEqual(self.window.ports.count(), 0)
        self.assertIsNone(self.app.activeModalWidget())
        self.assertIn("stopped answering", self.window.connection_activity.text.text())

    def test_closing_while_reading_stops_promptly(self):
        stop = threading.Event()
        def wait(command):
            if command == "show cdp neighbors detail": stop.wait(10); raise RuntimeError("cancelled")
        self.stack.hook, self.stack.cancel, self.stack.alive = wait, stop.set, lambda: False
        self.start(); self.until(lambda: self.window.reading)
        self.window.close(); self.until(lambda: not self.window.isVisible(), 3)

    def test_preview_does_not_read_neighbors_again(self):
        self.connect(); sent = []; self.stack.hook = sent.append
        self.window.service.preview(type(self.window.changes)({GI + "1": {"description": "x"}}))
        self.assertFalse([c for c in sent if "cdp" in c or "mac" in c])

    def test_every_family_reports_a_neighbor_and_an_address(self):
        for ident in DRIVERS:
            if ident == "cisco_ios": continue
            with self.subTest(ident):
                service = Service(demo_transport(ident), Store(self.folder.name), driver_id=ident)
                device = service.connect(); attach(device, service.read_connected(device).links)
                first, second = list(device.ports.values())[:2]
                self.assertTrue(second.neighbors); self.assertEqual(first.neighbor, "None reported")
                self.assertEqual([a.vlan for a in first.addresses], ["10"])


if __name__ == "__main__": unittest.main()

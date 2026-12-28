import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import time
import unittest
from types import SimpleNamespace
from threading import Event
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from switch_configurator.app import Window
from switch_configurator.storage import Store


class ConnectionFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def wait(self, window):
        deadline = time.monotonic() + 4
        while window.busy and time.monotonic() < deadline:
            self.app.processEvents(); QTest.qWait(10)
        self.assertFalse(window.busy)

    def test_no_ports_has_explanation_and_no_demo_fallback(self):
        with tempfile.TemporaryDirectory() as folder, patch('serial.tools.list_ports.comports', return_value=[]):
            w = Window(Store(folder)); w.show(); self.wait(w)
            self.assertFalse(w.connect_button.isEnabled())
            self.assertFalse(w.terminal_button.isEnabled())
            self.assertTrue(w.baud.isEnabled())
            self.assertIn('No COM ports', w.connection_activity.text.text())
            self.assertNotIn('Demo', [w.provisioning.mode.itemText(i) for i in range(w.provisioning.mode.count())])
            self.assertNotIn('Demo', [w.firewall_api.mode.itemText(i) for i in range(w.firewall_api.mode.count())])
            self.assertFalse(any('demo' in w.source.itemText(i).lower() for i in range(w.source.count())))
            w.connect_device(); self.assertIsNone(w.service)
            w.close()

    def test_rescan_runs_in_background_and_preserves_port_and_baud(self):
        ports = [SimpleNamespace(device='COM3', description='USB console'), SimpleNamespace(device='COM7', description='USB console')]
        with tempfile.TemporaryDirectory() as folder, patch('serial.tools.list_ports.comports', return_value=ports):
            w = Window(Store(folder)); w.show(); self.wait(w)
            w.source.setCurrentIndex(w.source.findData('COM7')); w.baud.setCurrentText('115200')
            gate = Event()
            def delayed(): gate.wait(2); return ports
            with patch('serial.tools.list_ports.comports', side_effect=delayed):
                w.scan_button.click(); self.app.processEvents()
                self.assertTrue(w.busy)
                self.assertTrue(w.connection_activity.bar.isVisible())
                self.assertIn('Scanning', w.connection_activity.text.text())
                self.assertFalse(w.scan_button.isEnabled())
                gate.set(); self.wait(w)
            self.assertEqual(w.source.currentData(), 'COM7')
            self.assertEqual(w.baud.currentText(), '115200')
            self.assertIn('Found 2', w.connection_activity.text.text())
            self.assertFalse(w.connection_activity.bar.isVisible())
            w.close()

    def test_scan_failure_is_visible_and_recoverable(self):
        with tempfile.TemporaryDirectory() as folder, patch('serial.tools.list_ports.comports', side_effect=OSError('Adapter unavailable')):
            w = Window(Store(folder)); w.show(); self.wait(w)
            self.assertIn('Adapter unavailable', w.connection_activity.text.text())
            self.assertTrue(w.scan_button.isEnabled())
            self.assertFalse(w.connect_button.isEnabled())
            w.close()

    def test_connection_failure_keeps_detail_and_restores_controls(self):
        ports = [SimpleNamespace(device='COM3', description='USB console')]
        with tempfile.TemporaryDirectory() as folder, patch('serial.tools.list_ports.comports', return_value=ports):
            w = Window(Store(folder)); w.show(); self.wait(w)
            w.source.setCurrentIndex(w.source.findData('COM3'))
            with patch('switch_configurator.transport.SerialTransport.connect', side_effect=TimeoutError('Console prompt timed out')), patch('switch_configurator.app.QMessageBox.critical'):
                w.connect_button.click()
                self.assertTrue(w.connection_activity.bar.isVisible())
                self.wait(w)
            self.assertIn('Console prompt timed out', w.connection_activity.text.text())
            self.assertIn('Raw console', w.connection_activity.text.text())
            self.assertFalse(w.connection_activity.bar.isVisible())
            self.assertTrue(w.connect_button.isEnabled())
            self.assertTrue(w.baud.isEnabled())
            w.close()

    def test_success_shows_stages_and_ready(self):
        from switch_configurator.transport import DemoTransport
        class Fixture(DemoTransport):
            def connect(self): self.progress('[stage] Waiting for console prompt…')
        ports = [SimpleNamespace(device='COM3', description='USB console')]
        with tempfile.TemporaryDirectory() as folder, patch('serial.tools.list_ports.comports', return_value=ports):
            w = Window(Store(folder)); w.show(); self.wait(w)
            w.source.setCurrentIndex(w.source.findData('COM3'))
            with patch('switch_configurator.app.SerialTransport', return_value=Fixture()):
                w.connect_button.click(); self.wait(w)
            self.assertIn('Ready', w.connection_activity.text.text())
            self.assertIn('Waiting for console prompt', w.transcript.toPlainText())
            self.assertIn('Identifying device OS', w.transcript.toPlainText())
            self.assertTrue(w.device.ports)
            w.close()

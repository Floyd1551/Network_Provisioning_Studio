import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from PySide6.QtWidgets import QApplication, QPushButton
from switch_configurator.app import STYLE


class FeedbackStyleTests(unittest.TestCase):
    def test_disabled_primary_button_is_visually_distinct(self):
        app = QApplication.instance() or QApplication([])
        previous = app.styleSheet()
        try:
            app.setStyleSheet(STYLE)
            button = QPushButton('Connect'); button.setObjectName('primary')
            button.resize(120, 40); button.show(); app.processEvents()
            enabled = button.grab().toImage().pixelColor(12, 12)
            button.setEnabled(False); app.processEvents()
            disabled = button.grab().toImage().pixelColor(12, 12)
            self.assertNotEqual(enabled, disabled, 'Disabled Connect must not retain the active teal background')
            self.assertLess(disabled.lightness(), enabled.lightness())
            button.close()
        finally:
            app.setStyleSheet(previous)

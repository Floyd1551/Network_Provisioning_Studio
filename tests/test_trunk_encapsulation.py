"""Switches that also support ISL refuse a trunk until its encapsulation is named, as a WS-C3750X did."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import re
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication
from switch_configurator.dialogs import ReviewDialog
from switch_configurator.model import ChangeSet
from switch_configurator.service import Service
from switch_configurator.storage import Store
from switch_configurator.transport import DemoTransport
from switch_configurator.undo import reverse

PORT, OTHER = "GigabitEthernet1/0/2", "GigabitEthernet1/0/3"
NAMED = "switchport trunk encapsulation dot1q"


class Catalyst(DemoTransport):
    def __init__(self, kind="negotiate"):
        super().__init__(); self.kind, self.asked = {name: kind for name in self.ports}, []

    def command(self, command):
        if m := re.fullmatch(r"show interfaces (\S+) switchport \| include Administrative Trunking", command):
            self.asked.append(m[1])
            return f"Administrative Trunking Encapsulation: {self.kind[m[1]]}" if self.kind[m[1]] else "% Invalid input detected at '^' marker."
        name = self.context[1] if self.context else ""
        if command == NAMED: self.kind[name] = "dot1q"; return ""
        if command == "switchport mode trunk" and self.kind[name] == "negotiate":
            return 'Command rejected: An interface whose trunk encapsulation is "Auto" can not be configured to "trunk" mode.'
        return super().command(command)


class EncapsulationTests(unittest.TestCase):
    def service(self, kind="negotiate"):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.switch = Catalyst(kind); service = Service(self.switch, Store(folder.name)); service.connect()
        return service

    def test_named_just_before_the_trunk_and_applied(self):
        service = self.service(); preview = service.preview(ChangeSet({PORT: {"mode": "trunk", "portfast": "disabled"}}))
        at = preview.commands.index(NAMED)
        self.assertEqual(preview.commands[at + 1], "switchport mode trunk")
        after, _, problems = service.apply(preview)
        self.assertEqual((after.ports[PORT].config["mode"], problems), ("trunk", []))

    def test_left_out_where_the_switch_does_not_need_it(self):
        for kind in ("dot1q", "isl", ""):
            with self.subTest(kind): self.assertNotIn(NAMED, self.service(kind).preview(ChangeSet({PORT: {"mode": "trunk"}})).commands)

    def test_only_ports_becoming_trunks_are_asked(self):
        service = self.service(); preview = service.preview(ChangeSet({PORT: {"mode": "trunk"}, OTHER: {"description": "Desk"}}))
        self.assertEqual((self.switch.asked, preview.commands.count(NAMED)), ([PORT], 1))

    def test_undo_returns_to_an_access_port(self):
        service = self.service(); _, path, _ = service.apply(service.preview(ChangeSet({PORT: {"mode": "trunk"}})))
        changes, _ = reverse(path, service.discover())
        after, _, _ = service.apply(service.preview(changes))
        self.assertEqual(after.ports[PORT].config["mode"], "access")


class SmallScreenTests(unittest.TestCase):
    def test_review_window_stays_above_the_taskbar(self):
        app = QApplication.instance() or QApplication([])
        with patch.object(ReviewDialog, "screen") as screen:
            screen.return_value.availableGeometry.return_value = QRect(0, 0, 1366, 720)
            dialog = ReviewDialog("Switch", ["end"], (), "Note")
        dialog.show(); app.processEvents()
        self.assertLessEqual(dialog.height(), 680); dialog.close()


if __name__ == "__main__": unittest.main()

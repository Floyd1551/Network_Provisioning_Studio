import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from switch_configurator.chrome import plain, rows_html
from switch_configurator.theme import CABLES, ERROR, LINK, cable_colors
import test_auto_window
import test_panel_window


class ThemeTests(unittest.TestCase):
    def test_each_vlan_has_one_color_that_is_not_a_status_color(self):
        colors = cable_colors({1, 10, 20, 30})
        self.assertEqual(len(set(colors.values())), 4)
        self.assertEqual(colors, cable_colors([30, 20, 10, 1]))
        self.assertFalse({LINK, ERROR} & set(CABLES))
        self.assertEqual(len(cable_colors(range(1, 60))), 59)

    def test_settings_are_described_in_words(self):
        self.assertEqual(plain("enabled", False, {}), "Turned off")
        self.assertEqual(plain("access_vlan", 10, {10: "STAFF"}), "10 STAFF")
        self.assertEqual(plain("voice_vlan", None, {}), "None")

    def test_text_from_a_device_is_not_treated_as_markup(self):
        self.assertNotIn("<img", rows_html([("Device", "<img src='file:///x'>")]))


class StartTests(test_auto_window.AutoWindowTests):
    def test_start_page_follows_the_cable(self):
        w = self.window
        self.assertEqual(w.workspaces.currentWidget(), w.start_page); self.assertFalse(w.manual.isVisible())
        self.assertIn("Plug in", w.start_page.title.text())
        w.start_page.choose.click(); self.assertTrue(w.manual.isVisible())
        self.ports = [test_auto_window.cable()]; self.until(lambda: w.device and not w.busy)
        self.assertEqual(w.workspaces.currentIndex(), 0); self.assertFalse(w.manual.isVisible())
        self.assertIn("Connected on", w.session.text()); self.assertIn("9600", w.session.text())
        w.disconnect_device()
        self.assertEqual(w.start_page.title.text(), "Ready to connect"); self.assertTrue(w.connect_button.isVisible()); self.assertTrue(w.connect_button.isEnabled())

    def test_turning_automatic_connection_off_shows_the_controls(self):
        self.window.auto_check.setChecked(False)
        self.assertTrue(self.window.manual.isVisible()); self.assertIn("off", self.window.start_page.text.text())

    def test_the_side_menu_opens_every_page(self):
        w = self.window
        self.assertEqual(w.tabs.count(), 8)
        for index in range(8):
            w.rail.group.button(index).click(); self.assertEqual(w.tabs.currentIndex(), index)
        w.tabs.setCurrentIndex(0); self.assertTrue(w.rail.group.button(0).isChecked())


class DeviceTests(test_panel_window.PanelWindowTests):
    def test_details_name_the_vlan_and_the_pending_change(self):
        self.connect(); name = test_panel_window.GI + "2"
        self.window.changes.ports[name] = {"enabled": False}; self.window.render_ports()
        self.click(name); text = self.window.details.toPlainText()
        for part in ("10 STAFF", "Turned on", "Waiting to be applied", "Turned off"): self.assertIn(part, text)
        self.assertNotIn("access_vlan", text)
        self.assertEqual(self.window.pending.text(), "Waiting to be applied: 1 port")
        self.assertIn("10 STAFF", self.window.legend.text())

    def test_a_48_port_stack_fits_the_smallest_window(self):
        self.window.resize(1100, 740); self.connect()
        self.assertEqual(self.window.ports.horizontalScrollBar().maximum(), 0)

    def test_history_lists_changes_and_their_commands(self):
        self.connect(); store = self.window.store
        store.begin(self.window.device, self.window.changes, ["interface Gi1/0/1", "shutdown"]); self.window.update_history()
        page = self.window.history
        self.assertEqual(page.list.topLevelItemCount(), 1); self.assertEqual(page.list.topLevelItem(0).text(1), self.window.device.hostname)
        page.list.setCurrentItem(page.list.topLevelItem(0)); self.assertIn("shutdown", page.commands.toPlainText())
        self.window.update_history(); self.assertIn("shutdown", page.commands.toPlainText())


# Only run the tests defined here, not the ones inherited with the fixtures.
for case, base in ((StartTests, test_auto_window.AutoWindowTests), (DeviceTests, test_panel_window.PanelWindowTests)):
    for name in dir(base):
        if name.startswith("test_") and name not in vars(case): setattr(case, name, None)

del case, base, name  # or unittest would load them as more test classes

if __name__ == "__main__": unittest.main()

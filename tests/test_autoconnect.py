import unittest
from types import SimpleNamespace
from switch_configurator.autoconnect import AutoConnect, describe


def usb(device="COM3", vid=0x0403, serial="A1"):
    return describe(SimpleNamespace(device=device, description="USB Serial Port", vid=vid, pid=0x6001, serial_number=serial, location=None))


class AutoConnectTests(unittest.TestCase):
    def test_only_usb_adapters_that_are_not_maker_boards(self):
        self.assertTrue(usb().eligible)
        self.assertFalse(usb(vid=0x2341).eligible)
        self.assertFalse(describe(SimpleNamespace(device="COM1", description="Bluetooth link")).eligible)

    def test_new_port_is_offered_then_retried_after_silence(self):
        auto = AutoConnect(); port = usb()
        self.assertEqual(auto.update([port]), ([port], []))
        self.assertEqual(auto.next_port(100), port)
        auto.silent("COM3", 100)
        self.assertIsNone(auto.next_port(114)); self.assertEqual(auto.next_port(115), port)

    def test_held_until_replugged(self):
        auto = AutoConnect(); port = usb(); auto.update([port]); auto.hold("COM3")
        self.assertIsNone(auto.next_port(9999))
        self.assertEqual(auto.update([]), ([], [port]))
        auto.update([port]); self.assertEqual(auto.next_port(0), port)

    def test_ignored_port_follows_the_adapter(self):
        auto = AutoConnect([usb().key]); auto.update([usb("COM9")])
        self.assertIsNone(auto.next_port(0))
        auto.ignore(usb().key, False); self.assertEqual(auto.next_port(0).device, "COM9")

    def test_one_silent_cable_does_not_block_another(self):
        auto = AutoConnect(); auto.update([usb("COM3"), usb("COM4", serial="B2")]); auto.silent("COM3", 0)
        self.assertEqual(auto.next_port(1).device, "COM4")


if __name__ == "__main__": unittest.main()

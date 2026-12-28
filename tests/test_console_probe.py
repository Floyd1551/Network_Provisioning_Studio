import unittest
from switch_configurator.console_probe import Cancelled, detect_baud, readable
from fake_console import FakeConsole

FAST = dict(listen=0.01, reply=0.05)


class ProbeTests(unittest.TestCase):
    def test_finds_speed_after_noise(self):
        console = FakeConsole(lambda data: b"\r\nSwitch>", baud=115200)
        found = detect_baud(console, **FAST)
        self.assertEqual((found.baud, found.prompted), (115200, True))
        self.assertIn(b"Switch>", found.data)
        self.assertEqual(console.baudrate, 115200)

    def test_last_good_speed_is_tried_first(self):
        console = FakeConsole(lambda data: b"\r\nSwitch>", baud=38400)
        self.assertEqual(detect_baud(console, preferred=38400, **FAST).baud, 38400)
        self.assertEqual(len(console.written), 1)

    def test_booting_device_is_found_without_transmitting(self):
        console = FakeConsole(lambda data: b"", boot=[b"Loading flash:c3750e-universalk9-mz.bin...\r\n"])
        found = detect_baud(console, **FAST)
        self.assertEqual((found.baud, found.prompted), (9600, False))
        self.assertEqual(console.written, [])

    def test_wrong_speed_noise_is_not_text(self):
        for data in (b"", b"\r\n", b"x", b"\x00\xff\xf8", b"a\x80\xf8b#", b"\xc3\xbf\x00>", b"Kq"):
            with self.subTest(data=data): self.assertFalse(readable(data))
        for data in (b"\r\nSwitch>", b"\r\nR1#", b"Username: ", b"\x1b[24;1HSwitch# ", b"[admin@MikroTik] > "):
            with self.subTest(data=data): self.assertTrue(readable(data))

    def test_silence_is_no_result(self):
        self.assertIsNone(detect_baud(FakeConsole(lambda data: b""), listen=0.001, reply=0.002))

    def test_cancel_stops_immediately(self):
        console = FakeConsole(lambda data: b"")
        with self.assertRaises(Cancelled): detect_baud(console, cancelled=lambda: True, **FAST)
        self.assertEqual(console.written, [])


if __name__ == "__main__": unittest.main()

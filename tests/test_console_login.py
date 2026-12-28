import unittest
from unittest.mock import patch
from switch_configurator.console_probe import Cancelled
from switch_configurator.transport import Login, SerialTransport
from fake_console import CiscoConsole, FakeConsole


class LoginTests(unittest.TestCase):
    def connect(self, console, answers=(), baud=9600, on_ask=None):
        """Connect against a fake; returns (transport, requests, error)."""
        requests, answers = [], list(answers)
        def ask(request):
            requests.append(request)
            if on_ask: on_ask(console, len(requests))
            return answers.pop(0) if answers else None
        transport = SerialTransport("COM3", baud, timeout=0.2, login=ask)
        transport.boot_quiet = transport.boot_retry = 0.02
        with patch("serial.Serial", return_value=console):
            try: transport.connect()
            except Exception as error: return transport, requests, error
        return transport, requests, None

    def test_full_login_and_enable(self):
        device = CiscoConsole()
        transport, requests, error = self.connect(FakeConsole(device), [Login("admin", "pw", "en")])
        self.assertIsNone(error)
        self.assertEqual((transport.hostname, transport.prompt_style), ("SW-01", "hash"))
        self.assertEqual([(r.kind, r.asks_username) for r in requests], [("login", True)])

    def test_password_only_console(self):
        device = CiscoConsole(username="", secret="", state="pass")
        transport, requests, error = self.connect(FakeConsole(device), [Login("", "pw")])
        self.assertIsNone(error)
        self.assertFalse(requests[0].asks_username)

    def test_enable_without_password_never_asks(self):
        transport, requests, error = self.connect(FakeConsole(CiscoConsole(secret="", state="exec")))
        self.assertIsNone(error)
        self.assertEqual(requests, [])

    def test_missing_enable_password_is_requested_with_hostname(self):
        transport, requests, error = self.connect(FakeConsole(CiscoConsole()), [Login("admin", "pw"), Login(secret="en")])
        self.assertIsNone(error)
        self.assertEqual((requests[1].kind, requests[1].hostname), ("enable", "SW-01"))

    def test_rejected_login_asks_again_and_stops_at_three(self):
        device = CiscoConsole()
        transport, requests, error = self.connect(FakeConsole(device), [Login("admin", "bad")] * 5)
        self.assertRegex(str(error), "rejected")
        self.assertEqual(len(requests), 3)
        self.assertRegex(requests[1].error, "rejected")
        self.assertEqual(sum(line == "bad" for _, line in device.log), 3)
        self.assertTrue(transport.console_required)

    def test_rejected_enable_asks_again(self):
        transport, requests, error = self.connect(FakeConsole(CiscoConsole(state="exec")), [Login(secret="no"), Login(secret="en")])
        self.assertIsNone(error)
        self.assertEqual([r.kind for r in requests], ["enable", "enable"])

    def test_cancelled_form_sends_nothing(self):
        device = CiscoConsole()
        console = FakeConsole(device)
        transport, requests, error = self.connect(console, [None])
        self.assertIsInstance(error, Cancelled)
        self.assertEqual(console.written, [b"\r"])
        self.assertFalse(console.is_open)

    def test_prompt_that_expired_while_form_was_open_is_read_again(self):
        device = CiscoConsole(state="pass"); device.name = "admin"
        def expire(console, count):
            if count == 1:
                device.state = "user"
                console.queue.append(b"\r\n% Password: timeout expired!\r\nUsername: ")
        transport, requests, error = self.connect(FakeConsole(device), [Login("admin", "pw", "en")] * 2, on_ask=expire)
        self.assertIsNone(error)
        self.assertRegex(requests[1].error, "timed out")
        self.assertNotIn(("user", "pw"), device.log)

    def test_log_message_while_form_is_open_does_not_ask_again(self):
        def chatter(console, count): console.queue.append(b"\r\n*Mar 1 00:01:02: %LINK-3-UPDOWN: Interface Gi1/0/1, changed state to up\r\n")
        transport, requests, error = self.connect(FakeConsole(CiscoConsole()), [Login("admin", "pw", "en")], on_ask=chatter)
        self.assertIsNone(error)
        self.assertEqual(len(requests), 1)

    def test_password_is_never_in_error_or_progress(self):
        messages = []
        console = FakeConsole(CiscoConsole())
        transport = SerialTransport("COM3", 9600, timeout=0.1, login=lambda r: Login("admin", "hunter2"))
        transport.progress = messages.append
        with patch("serial.Serial", return_value=console):
            with self.assertRaises(RuntimeError) as caught: transport.connect()
        self.assertNotIn("hunter2", str(caught.exception) + "".join(messages))

    def test_automatic_speed_then_login(self):
        transport, requests, error = self.connect(FakeConsole(CiscoConsole(state="priv"), baud=115200), baud=None)
        self.assertIsNone(error)
        self.assertEqual((transport.baud, transport.hostname), (115200, "SW-01"))

    def test_silent_port_is_marked_no_reply(self):
        transport = SerialTransport("COM3", None, login=lambda r: None)
        with patch("serial.Serial", return_value=FakeConsole(lambda data: b"")), \
             patch("switch_configurator.transport.detect_baud", return_value=None):
            with self.assertRaises(TimeoutError): transport.connect()
        self.assertTrue(transport.no_reply)
        self.assertFalse(transport.console_required)

    def test_booting_device_is_waited_for(self):
        boot = [b"Loading image...\r\n", b"", b"", b"POST: passed\r\n"]
        transport, requests, error = self.connect(FakeConsole(CiscoConsole(state="priv"), boot=boot), baud=None)
        self.assertIsNone(error)
        self.assertEqual(transport.hostname, "SW-01")

    def test_unrecognized_prompt_needs_console(self):
        transport, requests, error = self.connect(FakeConsole(lambda data: b"\r\nMainMenu: 1) Status 2) Setup ? "))
        self.assertIsInstance(error, RuntimeError)
        self.assertTrue(transport.console_required)

    def test_link_check(self):
        device = CiscoConsole(state="priv")
        console = FakeConsole(device)
        transport, _, _ = self.connect(console)
        self.assertTrue(transport.alive(0.05))
        device.host = "SW-02"; self.assertFalse(transport.alive(0.05))
        console.respond = lambda data: b""; self.assertFalse(transport.alive(0.05))


if __name__ == "__main__": unittest.main()

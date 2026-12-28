import time
import unittest
from unittest.mock import patch
from switch_configurator.transport import SerialTransport


class FakeSerial:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.is_open = True
        self.written = []
    @property
    def in_waiting(self): return len(self.chunks[0]) if self.chunks else 0
    def read(self, count): return self.chunks.pop(0) if self.chunks else b""
    def write(self, value): self.written.append(value)
    def reset_input_buffer(self): pass
    def close(self): self.is_open = False


class SlowSerial(FakeSerial):
    def read(self, count):
        time.sleep(.02)
        return super().read(count)


class SerialTests(unittest.TestCase):
    def ready(self, chunks, timeout=.1):
        transport = SerialTransport('COM3', timeout=timeout)
        transport.serial, transport.hostname = SlowSerial(chunks), 'SW-01'
        return transport

    def test_long_output_continues_while_data_arrives(self):
        chunks = [b'line %d\r\n' % n for n in range(20)] + [b'SW-01#']
        self.assertIn('line 19', self.ready(chunks).command('show running-config'))

    def test_silence_and_endless_output_still_stop(self):
        with self.assertRaises(TimeoutError): self.ready([b'line\r\n']).command('show version')
        transport = self.ready([b'noise\r\n'] * 1000); transport.response_limit = .2
        with self.assertRaises(TimeoutError): transport.command('show version')

    def test_cisco_startup_gate_gets_one_additional_enter(self):
        class StartupSerial(FakeSerial):
            def write(self, value):
                super().write(value)
                self.chunks.append(b'Press RETURN to get started!\r\n' if len(self.written) == 1 else b'\r\nSW-01#')
        fake = StartupSerial([])
        with patch('serial.Serial', return_value=fake):
            transport = SerialTransport('COM3', timeout=0.01)
            transport.connect()
            self.assertEqual(transport.hostname, 'SW-01')
            self.assertEqual(fake.written, [b'\r', b'\r'])
            transport.close()

    def test_startup_retry_is_bounded_and_setup_question_is_not_answered(self):
        for data, expected in ((b'Press RETURN to get started!\n', 2),
                               (b'Would you like to enter the initial configuration dialog? [yes/no]:', 1)):
            class RepeatingSerial(FakeSerial):
                def write(self, value):
                    super().write(value); self.chunks.append(data)
            fake = RepeatingSerial([])
            with self.subTest(data=data), patch('serial.Serial', return_value=fake):
                with self.assertRaises((RuntimeError, TimeoutError)):
                    SerialTransport('COM3', timeout=0.01).connect()
                self.assertEqual(len(fake.written), expected)
                self.assertFalse(fake.is_open)

    def test_login_states_provide_specific_console_instructions(self):
        for data, expected in ((b'Username:', 'username'), (b'PASSWORD:', 'password'),
                               (b'Switch>', 'enable'), (b'Switch(config)#', r'Ctrl\+Z')):
            fake = FakeSerial([data])
            with self.subTest(data=data), patch('serial.Serial', return_value=fake):
                transport = SerialTransport('COM3', timeout=0.01)
                with self.assertRaisesRegex(RuntimeError, expected): transport.connect()
                self.assertTrue(transport.console_required)
                self.assertFalse(fake.is_open)

    def test_silent_timeout_identifies_port_and_baud_without_console_content(self):
        fake = FakeSerial([])
        with patch('serial.Serial', return_value=fake):
            with self.assertRaisesRegex(TimeoutError, 'COM3.*9600.*No console data'):
                SerialTransport('COM3', timeout=0.01).connect()
            self.assertFalse(fake.is_open)

    def transport(self, chunks):
        transport = SerialTransport("FAKE", timeout=0.01)
        transport.hostname = "SW-01"
        transport.serial = FakeSerial(chunks)
        return transport

    def test_chunked_response_and_exact_prompt(self):
        transport = self.transport([b"show version\r\nCisco IOS text # is not a prompt\r\n", b"SW-", b"01#"])
        self.assertEqual(transport.command("show version"), "Cisco IOS text # is not a prompt")
        self.assertEqual(transport.serial.written, [b"show version\r"])

    def test_configuration_prompt(self):
        transport = self.transport([b"interface Gi1/0/1\r\nSW-01(config-if)#"])
        self.assertEqual(transport.command("interface Gi1/0/1"), "")

    def test_pagination_is_not_complete(self):
        with self.assertRaisesRegex(RuntimeError, "Paging"):
            self.transport([b"partial\r\n--More--"]).command("show running-config")

    def test_timeout_is_not_success(self):
        with self.assertRaises(TimeoutError): self.transport([b"partial data"]).command("show running-config")

    def test_different_host_prompt_is_not_success(self):
        with self.assertRaises(TimeoutError): self.transport([b"SW-02#"]).command("show version")

    def test_multiline_injection_rejected(self):
        with self.assertRaises(ValueError): self.transport([]).command("show version\nreload")

    def test_vendor_configuration_prompts(self):
        cases = (("hash", "OS10", b"OS10(conf-if-eth1/1/1)#"),
                 ("hash", "switch", b"switch(config-if-Et1)#"),
                 ("junos", "admin@switch", b"[edit]\nadmin@switch#"),
                 ("junos", "admin@switch", b"admin@switch>"),
                 ("exos", "LAB", b"* Slot-1 LAB.17 #"))
        for style, hostname, response in cases:
            with self.subTest(style=style, response=response):
                transport = self.transport([b"show test\nvalue\n" + response])
                transport.hostname, transport.prompt_style = hostname, style
                self.assertEqual(transport.command("show test"), "value")

    def test_initial_prompts_select_correct_dialect(self):
        for prompt, style, host in ((b"LAB#", "hash", "LAB"), (b"admin@LAB>", "junos", "admin@LAB"), (b"* Slot-1 LAB.1 #", "exos", "LAB")):
            with self.subTest(prompt=prompt):
                fake = FakeSerial([prompt])
                with patch("serial.Serial", return_value=fake):
                    transport = SerialTransport("FAKE", timeout=0.01)
                    transport.connect()
                    self.assertEqual((transport.prompt_style, transport.hostname), (style, host))
                    transport.close()
                    self.assertFalse(fake.is_open)

    def test_identity_probe_can_advance_a_paged_read_only_response(self):
        transport = self.transport([b"show version\nCisco IOS\n--More--", b"\nVersion 17.9\nSW-01#"])
        output = transport.probe("show version")
        self.assertIn("Version 17.9", output)
        self.assertEqual(transport.serial.written, [b"show version\r", b" "])
        self.assertFalse(transport.allow_paging)
        with self.assertRaises(ValueError): transport.probe("configure terminal")

    def test_login_and_unprivileged_prompts_are_rejected(self):
        for prompt in (b"Username:", b"Password:", b"Switch>"):
            fake = FakeSerial([prompt])
            with self.subTest(prompt=prompt), patch("serial.Serial", return_value=fake):
                with self.assertRaises(RuntimeError): SerialTransport("FAKE", timeout=0.01).connect()
                self.assertFalse(fake.is_open)


if __name__ == "__main__": unittest.main()

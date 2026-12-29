"""Synchronous transports. The GUI runs these exclusively on a worker thread."""
from dataclasses import dataclass
import re
import zlib
import threading
import time
from typing import Protocol
from .console_probe import Cancelled, clean, detect_baud
from .driver import config_blocks, parse_port, field_command
from .model import Port


class Transport(Protocol):
    simulated: bool
    def connect(self): ...
    def command(self, command: str) -> str: ...
    def close(self): ...


@dataclass
class LoginRequest:
    kind: str  # "login", "enable", or "setup" when a new device offers its own setup questions
    hostname: str = ""
    asks_username: bool = False
    error: str = ""
    expired: bool = False


@dataclass(repr=False)
class Login:
    username: str = ""
    password: str = ""
    secret: str = ""


# Factory names such as "ProCurve Switch 2910al-24G" and "ICX7150-48P Router" contain spaces.
NAME = r"[\w.-]+|(?:HP|HPE|ProCurve|Aruba)(?: [\w.+-]+)+|[\w.-]+ (?:Switch|Router)"
HASH = rf"({NAME})#"
JUNOS = r"([\w.-]+@[\w.-]+(?:\([\w-]+\))?)>"  # PAN-OS adds its high-availability role
ANGLE = r"<([\w.-]+)>"
PAREN = r"\(([^()\n]+)\) >"
APC = r"((?i:apc))>"
CYBERPOWER = r"((?i:CyberPower)) >"
BRACKET = r"\[([\w.-]+)\]>"
SHELL = r"((?:(?:[\w.-]+@)?[\w.-]+:[~/]\S* ?)?[$#])"  # a Linux prompt, often just "$" or "#"
FORTI = r"([\w.-]+) [#$]"
MIKROTIK = r"(?:.*> )?(\[[^\]\s]+@[^\]\n]+\]) (?:/[^>\n]*)?>"
ROOT_SHELL = r"(?:^|\n)root@[\w.-]*(?:%|:~ #)\s*$"  # Junos opens a Unix shell for root
READY = ("forti", "mikrotik", "clish", "junos", "exos", "hash", "angle", "paren", "apc", "cyberpower", "bracket", "shell")
EXOS = r"\*?\s*(?:Slot-\d+\s+)?([\w.-]+)\.\d+\s+#"


def console_state(output):
    """Classify what the console is waiting for, using only the end of its output."""
    if re.search(r"\[yes/no\]:?\s*$|terminate autoinstall\?\s*\[yes\]:?\s*$", output, re.I): return "setup", ""
    if re.search(r"(?:enter|confirm) enable secret\s*:\s*$", output, re.I): return "newpass", ""
    if re.search(r"press\s+(?:<?return>?|<?enter>?|any key)[^\n]*\s*$", output, re.I): return "gate", ""
    if re.search(r"enable password is not set[^\0]*password\s*:\s*$", output, re.I): return "newpass", ""  # ASA 9.12 and later
    line = output.rsplit("\n", 1)[-1].strip()
    if re.search(r"(?:new|old|current|confirm|repeat|re-?type|re-?enter)\b[^\n]*password[^\n]*[:>]$", line, re.I): return "newpass", ""
    for style, pattern in (("junos", JUNOS), ("exos", EXOS), ("hash", HASH), ("angle", ANGLE), ("paren", PAREN), ("apc", APC), ("cyberpower", CYBERPOWER), ("bracket", BRACKET), ("shell", SHELL), ("forti", FORTI), ("mikrotik", MIKROTIK)):
        match = re.fullmatch(pattern, line)
        if match and not (style == "hash" and set(match[1]) <= set("-_.")): return style, match[1]
    if re.fullmatch(r"\S.*?\((?:config|conf|vlan|eth|dhcp)[^)\n]*\)#|[\w.-]+@[\w.-]+#|[\w.-]+ \([^)\n]+\) [#$]", line): return "config", ""
    match = re.fullmatch(rf"({NAME})>", line)
    if match: return "user", match[1]
    if re.search(r"password(?: for [^\n:]*)?\s*:$", line, re.I): return "password", ""
    match = re.search(r"(?:([\w.-]+) )?\b(?:user ?name|login ?name|login|user)\s*:$", line, re.I)
    if match: return "username", match[1] or ""
    return None, ""


class SerialTransport:
    simulated = False
    boot_quiet, boot_retry, boot_limit = 4, 5, 600
    response_limit = 900
    page_pause = 0.7

    def __init__(self, port, baud=9600, timeout=20, login=None, preferred=None):
        """baud=None finds the speed. login(LoginRequest) returns a Login, or None when the user cancels."""
        self.port, self.baud, self.timeout = port, baud, timeout
        self.login, self.preferred = login, preferred
        self.serial = self.found = None
        self.hostname = None
        self.prompt_style = "hash"
        self.allow_paging = self.paged = False  # paged: this system has no way to turn paging off for one session
        self.console_required = self.no_reply = False
        self.surveyable = False  # logged in, but at a prompt this app does not know
        self.stopped = threading.Event()
        self.lock = threading.Lock()

    def cancel(self): self.stopped.set()

    def _progress(self, text): getattr(self, "progress", lambda message: None)(text)

    def _open(self):
        import serial
        try:
            self.serial = serial.Serial(self.port, self.baud or 9600, timeout=0.1, write_timeout=3,
                                        bytesize=8, parity="N", stopbits=1, xonxoff=False, rtscts=False)
        except OSError as error:
            if "PermissionError" in str(error) or "Access is denied" in str(error):
                raise RuntimeError(f"{self.port} is in use by another program, such as a terminal. Close it there first.") from error
            raise

    def find(self):
        """Open the port and find its speed, keeping it open so connect() continues from the same prompt."""
        try:
            self._open()
            self.found = detect_baud(self.serial, self.preferred, self._progress, self.stopped.is_set)
            if self.found is None:
                self.no_reply = True
                raise TimeoutError(f"No device answered on {self.port} at any common speed. Check that the device is on and the console cable is seated.")
            self.baud = self.found.baud
            self._progress(f"[stage] Console found at {self.baud} baud.")
        except Exception:
            self.close()
            raise

    def connect(self):
        if self.baud is None: self.find()
        elif self.serial is None: self._open()
        try:
            found, self.found = self.found, None
            if found is None: self._progress("[stage] Waiting for console prompt…")
            self._establish(found.data if found else b"", bool(found and not found.prompted))
        except Exception:
            self.close()
            raise

    def _need_console(self, message):
        self.console_required = True
        raise RuntimeError(message)

    def _wait_for_boot(self, end):
        self._progress("[stage] Device is starting up. Waiting for it to finish…")
        quiet = time.monotonic()
        while time.monotonic() - quiet < self.boot_quiet and time.monotonic() < end:
            if self.stopped.is_set(): raise Cancelled("Connection attempt cancelled.")
            if self.serial.read(max(1, self.serial.in_waiting)): quiet = time.monotonic()

    def _read_state(self, data=b"", limit=None):
        """Return (state, hostname, output); state is None for silence or unrecognized text."""
        limit = limit or self.timeout
        end, quiet_limit = time.monotonic() + limit, min(limit, 3)
        output, last = clean(data.decode("utf-8", errors="replace")), time.monotonic()
        while True:
            if self.stopped.is_set(): raise Cancelled("Connection attempt cancelled.")
            chunk = self.serial.read(max(1, self.serial.in_waiting))
            if chunk:
                output = clean(output + chunk.decode("utf-8", errors="replace"))
                last = time.monotonic()
                if len(output) > 8_000_000: raise RuntimeError("Console response exceeds 8 MB.")
            else:
                # Classify only once the line is idle, so banner text is never mistaken for a prompt.
                state, host = console_state(output)
                if state: return state, host, output
                if output.strip() and time.monotonic() - last >= quiet_limit: return None, "", output
            if time.monotonic() >= end: return (*console_state(output), output)

    def _ask(self, request):
        """Ask the user. Returns (login, b""), or (None, data) if the console's prompt changed meanwhile."""
        self._progress("[stage] The device is asking for a login…" if request.kind == "login" else "[stage] The device is asking for its enable password…")
        self.serial.reset_input_buffer()
        login = self.login(request)
        if login is None or self.stopped.is_set(): raise Cancelled("Login cancelled. Click Connect to try again.")
        if any(ord(c) < 32 for c in login.username + login.password + login.secret): raise ValueError("Logins cannot contain control characters.")
        data = b""
        while self.serial.in_waiting: data += self.serial.read(self.serial.in_waiting)
        text = clean(data.decode("utf-8", errors="replace"))
        moved = console_state(text)[0] or re.search(r"timed? ?out|expired|now available", text, re.I)
        return (None, data) if moved else (login, b"")

    def _establish(self, data, booting):
        """Advance through login states to a privileged prompt. Never answers setup questions."""
        send = lambda text: self.serial.write(text.encode("utf-8") + b"\r")
        login, asked, gates, enabled = None, {"login": 0, "enable": 0}, 0, False
        mikrotik = shell = skipping = False
        sent, error, hostname, expired = None, "", "", False
        boot_end = time.monotonic() + self.boot_limit
        if booting: self._wait_for_boot(boot_end)
        if booting or not data:
            data = b""
            send("")
        while True:
            state, host, output = self._read_state(data, self.boot_retry if booting else None)
            data, hostname = b"", host or hostname
            mikrotik = mikrotik or "mikrotik" in output.lower()
            if not shell and re.search(ROOT_SHELL, output):
                shell = True
                send("cli"); continue
            if shell and state == "user": state = "junos"  # a Juniper without a name shows only "root>"
            # Check Point has no enable mode, and says so with this message.
            if state == "user" and sent == "enable" and re.search(r"CLINFR\d+\s+Invalid command", output): state = "clish"
            if state is None:
                if booting and time.monotonic() < boot_end:
                    if output.strip(): self._wait_for_boot(boot_end)
                    send(""); continue
                if not output.strip():
                    self.no_reply = True
                    raise TimeoutError(f"{self.port} at {self.baud} baud: No console data. Check the cable, the device power and the baud rate.")
                self.surveyable = bool(re.search(r"[>#$%\]]\s*$", output))
                self._need_console("The device answered, but its prompt was not recognized. Continue in Raw console.")
            if state in READY:
                self.hostname, self.prompt_style = host, state
                self.paged = state == "forti"
                return
            if state == "newpass": self._need_console("The device wants its password changed before it can be used. Do that in Raw console, then reconnect.")
            if state == "setup":
                message = "The device is asking its first-time setup question. Answer it in Raw console, then reconnect."
                asks = re.search(r"initial configuration dialog|terminate autoinstall", output[-400:], re.I)
                if not asks or self.login is None: self._need_console(message)
                if not skipping:
                    self._progress("[stage] This device is new or was erased. Waiting for your answer…")
                    skipping = self.login(LoginRequest("setup")) is not None
                    if self.stopped.is_set(): raise Cancelled("Connection attempt cancelled.")
                    if not skipping: self._need_console(message)
                send("yes" if "terminate" in asks[0].lower() else "no")
                booting, boot_end = True, time.monotonic() + self.boot_limit
                continue
            if state == "config": self._need_console("The device is in configuration mode, possibly with someone's unfinished work. Send Ctrl+Z in Raw console, then reconnect.")
            if state == "gate":
                gates += 1
                if gates > 3 or (gates > 1 and not asked["login"]): self._need_console("The device keeps asking for Return. Continue in Raw console.")
                send(""); continue
            if self.login is None:
                self._need_console({"username": "The device is asking for a username. Log in with Raw console, then reconnect.",
                                    "password": "The device is asking for a password. Log in with Raw console, then reconnect.",
                                    "user": "The device is not in privileged mode. Enter enable in Raw console, then reconnect."}[state])
            if state == "user":
                if sent == "secret": error = "The device rejected that enable password."
                elif enabled: self.surveyable = True; self._need_console("The device did not allow enable mode. Continue in Raw console.")
                enabled, sent = True, "enable"
                send("enable"); continue
            # A repeated prompt after a password means the device refused it; never resend it.
            if sent == "password" or (sent == "secret" and state == "username"): error, login, sent = "The device rejected that login.", None, None
            elif sent == "secret": error, sent = "The device rejected that enable password.", "enable"
            kind = "enable" if sent == "enable" and state == "password" else "login"
            if kind == "enable" and login and login.secret and not error:
                send(login.secret); sent = "secret"; continue
            if state == "password" and sent == "username":
                send(login.password); sent = "password"; continue
            if asked[kind] >= 3: self._need_console(error + " Stopped after three attempts to avoid a lockout.")
            asked[kind] += 1
            answer, data = self._ask(LoginRequest(kind, hostname, state == "username", error, expired))
            if answer is None:
                asked[kind] -= 1
                gates, sent, enabled, expired = 0, None, False, True
                error = "The console timed out while the form was open. Please confirm the login."
                continue
            error, expired = "", False
            if kind == "enable": send(answer.secret); sent = "secret"
            else:
                login = answer
                # Asks RouterOS for plain text without colors or wrapping, for this login only.
                if state == "username": send(login.username + ("+ct511w4098h" if mikrotik and "+" not in login.username else "")); sent = "username"
                else: send(login.password); sent = "password"

    def _read_prompt(self, limit=None, question="", reply="y"):
        """Read to the prompt. Without a limit, long output may continue while data keeps arriving.

        question is one the user has already agreed to answer with reply. It is answered once.
        """
        start = last = time.monotonic()
        output, page, before = "", 0, ""
        while time.monotonic() - start < (limit or self.response_limit) and time.monotonic() - last < (limit or self.timeout):
            if self.stopped.is_set(): raise Cancelled("Connection attempt cancelled.")
            chunk = self.serial.read(max(1, self.serial.in_waiting))
            if chunk: last = time.monotonic()
            output = clean(output + chunk.decode("utf-8", errors="replace"))
            if len(output) > 8_000_000: raise RuntimeError("Console response exceeds 8 MB.")
            host = re.escape(self.hostname)
            if self.prompt_style == "junos": pattern = host + r"[>#]"
            elif self.prompt_style == "exos": pattern = r"\*?\s*(?:Slot-\d+\s+)?" + host + r"\.\d+\s+#"
            elif self.prompt_style == "angle": pattern = rf"(?:<{host}>|\[[~*]?{host}(?:-[^\]\n]+)?\])"
            elif self.prompt_style == "paren": pattern = rf"\({host}\) >"
            elif self.prompt_style == "apc": pattern = host + ">"
            elif self.prompt_style == "cyberpower": pattern = host + " >"
            elif self.prompt_style == "bracket": pattern = rf"\[{host}\]>"
            elif self.prompt_style == "shell": pattern = host
            elif self.prompt_style == "clish": pattern = host + ">"
            elif self.prompt_style == "forti": pattern = host + r"(?: \([^)\n]+\))? [#$]"
            elif self.prompt_style == "mikrotik": pattern = rf"(?:{host} (?:/[^>\n]*)?> ?)+"
            else:
                # Cisco shortens a long name while configuring.
                brief = rf"(?:{host}|{re.escape(self.hostname[:16])}[\w.-]*)" if len(self.hostname) > 16 else host
                pattern = rf"(?:{host}|{brief}\((?:config|conf|vlan|eth|dhcp)[^)\n]*\))#"
            if re.search(r"(?:^|\n)" + pattern + r"[ \t]*$", output):
                # RouterOS repaints its prompt before the answer, so there it counts only once the line is quiet.
                if self.prompt_style == "mikrotik" and chunk: continue
                return before + output
            # A log message can be printed after the prompt, and Cisco does not repeat the prompt then.
            late = None if chunk or self.prompt_style != "hash" else re.search(r"(?:^|\n)" + pattern + r"[ \t]*(?=(?:\n[^\n]*%[A-Z][A-Z0-9_]*-\d-[A-Z0-9_]+:[^\n]*|\n[ \t]*)+$)", output)
            if late: return before + output[:late.end()]
            if question and not chunk and re.search(rf"(?:{question})\s*$", output):
                self.serial.write(reply.encode("ascii") + b"\r")
                before, output, question, last = output + "\n", "", "", time.monotonic()
                continue
            # Older IOS asks this when startup was written by other software. The user has not agreed to it, so decline.
            if not chunk and re.search(r"\[confirm\]\s*$", output):
                self.serial.write(b"n")
                raise RuntimeError("The device asked for an extra confirmation, which was declined. Finish this in Raw console: " + output.strip().splitlines()[-1])
            # Lantronix stops after a screen of text and waits for Space. Its manual does not say what it shows meanwhile.
            if self.prompt_style == "bracket" and not chunk and time.monotonic() - last >= self.page_pause and output.count("\n") - page >= 20:
                output = re.sub(r"[^\n]*$", "", output)
                page, last = output.count("\n"), time.monotonic()
                self.serial.write(b" ")
                continue
            pager = r"<--- More --->|--\s*[Mm][Oo][Rr][Ee]\s*--|---\(more[^)]*\)---|Press <SPACE> to continue|More: <space>,[^\n]*?<return>"
            if re.search(pager, output):
                if not self.allow_paging and not self.paged: raise RuntimeError("Paging detected; response is incomplete. Reconnect after disabling paging.")
                output = re.sub(pager, "\0" if self.prompt_style == "forti" else "", output)
                self.serial.write(b" ")
        raise TimeoutError("Console prompt timed out. Device state is uncertain; inspect the console and refresh before editing.")

    def alive(self, timeout=3):
        """Check the same device still answers. Sends only Enter."""
        with self.lock:
            try:
                self.serial.reset_input_buffer()
                self.serial.write(b"\r")
                self._read_prompt(timeout)
                return True
            except Exception: return False

    def command(self, command, question="", limit=None, reply="y"):
        if not self.serial or not self.serial.is_open: raise RuntimeError("Serial connection is closed.")
        if any(ord(c) < 32 for c in command): raise ValueError("Send one CLI command at a time.")
        # Drain unsolicited console messages before transmitting. Never discard a pending command response.
        with self.lock:
            self.serial.reset_input_buffer()
            self.serial.write(command.encode("ascii") + b"\r")
            output = self._read_prompt(limit, question, reply)
        output = re.sub(r"(?i), next page: Space, next line: [^,\n]*, quit: Control-C", "", output)
        output = re.sub(r"\0 *", "", output)  # FortiOS erases its page marker with spaces
        lines = output.splitlines()
        if self.prompt_style == "mikrotik":
            echo = max((i for i, line in enumerate(lines) if self.hostname in line and line.rstrip().endswith(command)), default=-1)
            lines = [line for line in lines[echo + 1:] if not line.strip().startswith(self.hostname + " ")]
            if lines and lines[0].strip() == command: lines.pop(0)
            return "\n".join(lines).strip()
        if lines and lines[0].strip() == command: lines.pop(0)
        if lines and lines[-1].strip().endswith(("#", ">", "]", "$")): lines.pop()
        # Junos emits edit context immediately before the configuration prompt.
        if self.prompt_style == "junos":
            lines = [line for line in lines if not re.fullmatch(r"\[edit[^\]]*\]|\{(?:master|backup|primary|secondary)(?::\w+)?\}", line.strip())]
        return "\n".join(lines).strip()

    def answer(self, command, question="", limit=240, reply="y"):
        """Send a command that is slow or asks one yes/no question the user has agreed to."""
        return self.command(command, question=question, limit=limit, reply=reply)

    def rename(self, hostname):
        """The next command changes the device's name, and so its prompt."""
        self.hostname = hostname

    def probe(self, command):
        from .vendors import probes
        if command not in probes(self.prompt_style): raise ValueError("Unsupported identity probe.")
        self.allow_paging = True
        try: return self.command(command)
        finally: self.allow_paging = False

    def close(self):
        if self.serial: self.serial.close()


def number_of(name): return int(name.rsplit("/", 1)[1]) + (24 if name.startswith("Ten") else 0)


def demo_optics(light):
    """Laid out as on a Catalyst 9000."""
    out = "mA: milliamperes, dBm: decibels (milliwatts), NA or N/A: not applicable.\n++ : high alarm, +  : high warning, -  : low warning, -- : low alarm.\nA2D readouts (if they differ), are reported in parentheses.\n"
    for title, unit, values, limits in (("Temperature", "Celsius", (31.2, 30.6, 33.0, 32.4), "75.0       70.0        0.0       -5.0"), ("Voltage", "Volts", (3.3,) * 4, "3.63       3.46       3.13       2.97"), ("Current", "milliamperes", (6.7, 6.9, 7.1, 6.8), "12.0       11.5        4.0        3.0"),
                                        ("Transmit Power", "dBm", (-2.3, -2.2, -2.6, -2.4), "1.7       -1.3       -7.3      -11.3"), ("Receive Power", "dBm", light, "2.0       -1.0       -9.9      -13.9")):
        out += f"\n{'Optical' if 'Power' in title else '':>24}          High Alarm  High Warn  Low Warn   Low Alarm\n             {title}        Threshold   Threshold  Threshold  Threshold\nPort         ({unit})          ({unit})   ({unit})  ({unit})  ({unit})\n---------    -----------------  ----------  ---------  ---------  ---------\n"
        low, warn = float(limits.split()[3]), float(limits.split()[2])
        out += "\n".join(f"Te1/1/{i}      {v}{' --' if v < low else ' -' if v < warn else ''}             {limits}" for i, v in enumerate(values, 1)) + "\n"
    return out


class DemoTransport:
    simulated = True

    def __init__(self, new=False):
        """new gives a switch as it is after its configuration was erased."""
        self.ports, self.host = {}, "Switch" if new else "LAB-ACCESS-01"
        self.saved, self.domain, self.addresses, self.gateway, self.users, self.lines, self.keys, self.crypto = "", "", {}, "", {}, [], False, True
        self.vlans = {1: "default"} if new else {1: "default", 10: "STAFF", 20: "VOICE", 30: "SECURITY", 99: "MANAGEMENT"}
        self.context, self.bundles, self.console = None, {}, []
        self.web, self.vstack, self.scramble = not new, None, False  # vstack None: this model does not have Smart Install
        self.reads, self.light = 0, (-40.0, -2.4, -10.6, -2.1)  # what the four SFP modules receive
        for number in range(1, 29):
            name = ("GigabitEthernet1/0/" + str(number)) if number <= 24 else ("TenGigabitEthernet1/1/" + str(number - 24))
            p = Port(name)
            p.config.update(mode="access", access_vlan=10, description=f"Desk {number:02}")
            if number <= 4: p.config.update(voice_vlan=20, description=f"Phone + desk {number:02}")
            if 9 <= number <= 12: p.config.update(access_vlan=30, description=f"Camera {number - 8}")
            if number > 24: p.config.update(mode="trunk", description="Distribution uplink", native_vlan=99)
            if number in (18, 19, 20): p.config.update(enabled=False, description="Reserved")
            if new: p = Port(name)
            self.ports[name] = p

    def connect(self): pass
    def close(self): pass

    def running(self):
        lines = ["version 17.9", "hostname " + self.host, "!"] + [f"username {name} privilege 15 secret 9 $9$simulated" for name in self.users]
        if self.scramble: lines.insert(1, "service password-encryption")
        if self.web: lines.append("ip http server")
        if self.domain: lines.append("ip domain name " + self.domain)
        for number, name in sorted(self.vlans.items()): lines += [f"vlan {number}", f" name {name}", "!"]
        for name, port in self.ports.items():
            lines.append("interface " + name)
            for key, value in port.config.items():
                if key in ("portfast", "bpduguard") and value == "default" or value == "dynamic auto": continue
                lines.append(" " + field_command(key, value))
            if "bundle" in port.metadata: lines.append(" channel-group {bundle} mode {protocol}".format(**port.metadata))
            lines.append("!")
        for number, port in sorted(self.bundles.items()):
            lines += [f"interface Port-channel{number}"] + [" " + field_command(k, port.config[k]) for k in ("mode", "access_vlan", "native_vlan", "allowed_vlans") if port.config[k] != "dynamic auto"] + ["!"]
        for name, address in self.addresses.items(): lines += ["interface " + name, " " + address, "!"]
        if self.gateway: lines.append(self.gateway)
        return "\n".join(lines + ["line con 0"] + self.console + ["line vty 0 4"] + self.lines + ["line vty 5 15"] + self.lines + ["end"])

    @staticmethod
    def lines_of(port): return [field_command(k, v) for k, v in port.config.items() if v not in ("default", "dynamic auto")]

    def stamp(self):
        """Different for every configuration, as the time of the last change is on a real switch."""
        return f"! Last configuration change at {zlib.crc32(self.running().encode())}"

    def rename(self, hostname): pass

    def command(self, command):
        if command == "show running-config": return self.stamp() + "\n" + self.running()
        if command == "show running-config | include configuration change": return self.stamp()
        if m := re.fullmatch(r"show running-config interface (\S+)", command):
            return "\n".join(["Building configuration...", "", "!", "interface " + m[1]] + [" " + line for line in config_blocks(self.running())[m[1]]] + ["end"]) if m[1] in self.ports else "% Invalid input detected at '^' marker."
        if m := re.fullmatch(r"show (?:interfaces (\S+) status|power inline (\S+))", command):
            name = m[1] or m[2]
            if name in self.ports: return "\n".join(line for line in DemoTransport.command(self, "show interfaces status" if m[1] else "show power inline").splitlines() if line.split()[0] in ("Port", name))
        if command == "show version": return "Cisco IOS XE Software, Version 17.9.4\nModel Number : C9300-24P\nSimulated device — no hardware attached"
        if command == "show vlan brief": return "\n".join(f"{n} {v} active" for n, v in sorted(self.vlans.items()))
        if command == "show interfaces status":
            result = ["Port Name Status Vlan Duplex Speed Type"]
            for i, (name, port) in enumerate(self.ports.items()):
                c = port.config
                state = "disabled" if not c["enabled"] else ("err-disabled" if i == 14 else "notconnect" if i % 5 == 4 else "connected")
                result.append(f"{name} {c['description'] or ' '} {state} {'trunk' if c['mode'] == 'trunk' else c['access_vlan']} a-full a-1000 {'SFP-10GBase-SR' if number_of(name) > 24 else '10/100/1000BaseTX'}")
            for number, port in sorted(self.bundles.items()):
                up = any(p.metadata.get("bundle") == number and p.config["enabled"] for p in self.ports.values())
                result.append(f"Po{number}  {'connected' if up else 'notconnect'} {'trunk' if port.config['mode'] == 'trunk' else port.config['access_vlan']} a-full a-1000")
            return "\n".join(result)
        if command == "show interfaces status err-disabled":
            return "Port      Name               Status       Reason               Err-disabled Vlans\n" + "\n".join(f"{line.split()[0]}  Desk 15  err-disabled bpduguard" for line in DemoTransport.command(self, "show interfaces status").splitlines() if " err-disabled " in line)
        if command == "show power inline":
            return "\n".join(f"{name} {'off' if p.config['poe'] == 'never' else 'auto'} {'on' if i < 12 and p.config['poe'] != 'never' else 'off'} {6.4 if i < 12 and p.config['poe'] != 'never' else 0.0} Ieee PD" for i, (name, p) in enumerate(self.ports.items()))
        if command == "show cdp neighbors detail":
            return ("Device ID: DIST-01\n  IP address: 10.0.99.1\nPlatform: cisco C9500-24Y4C,  Capabilities: Router Switch\nInterface: TenGigabitEthernet1/1/1,  Port ID (outgoing port): TenGigabitEthernet1/0/1\n"
                    "-------------------------\nDevice ID: SEP001122334455\n  IP address: 10.0.20.11\nPlatform: Cisco IP Phone 8841,  Capabilities: Host Phone\nInterface: GigabitEthernet1/0/1,  Port ID (outgoing port): Port 1")
        if command == "show lldp neighbors detail":
            return "------------------------------------------------\nLocal Intf: Gi1/0/2\nChassis id: 00aa.bb00.0002\nPort id: eth0\nSystem Name: AP-LOBBY\nManagement Addresses:\n    IP: 10.0.10.42"
        if command == "show lldp neighbors": return "Device ID           Local Intf     Hold-time  Capability      Port ID"
        if command == "show mac address-table":
            up = [line.split()[0] for line in self.command("show interfaces status").splitlines() if " connected " in line]
            access = [f"  {self.ports[n].config['access_vlan']}    00aa.bb00.{i:04x}    DYNAMIC     {n}" for i, n in enumerate(up) if not n.startswith("Ten")]
            return "\n".join(access + [f"  10    00cc.dd00.{i:04x}    DYNAMIC     Te1/1/1" for i in range(40)])
        if command == "show inventory": return 'NAME: "Switch 1", DESCR: "Demo Catalyst 9300"\nPID: C9300-24P, VID: V01, SN: SIMULATED\n' + "\n".join(f'NAME: "Te1/1/{i}", DESCR: "SFP-10GBase-SR"\nPID: SFP-10G-SR , VID: V03, SN: SFP{i}000' for i in range(1, 5))
        if command == "show interfaces transceiver detail": return demo_optics(self.light)
        if m := re.fullmatch(r"show interfaces (\S+)", command):
            if m[1] not in self.ports: return "% Invalid input detected at '^' marker."
            self.reads += 1; bad = 40 + 12 * self.reads if m[1].endswith("1/0/7") else 0
            return f"{m[1]} is up, line protocol is up (connected)\n  Full-duplex, 1000Mb/s, media type is 10/100/1000BaseTX\n  Total output drops: 0\n     {90000 + 500 * self.reads} packets input, 78283238 bytes, 0 no buffer\n     0 runts, 0 giants, 0 throttles\n     {bad} input errors, {bad} CRC, 0 frame, 0 overrun, 0 ignored\n     285811 packets output, 27449284 bytes, 0 underruns\n     0 babbles, 0 late collision, 0 deferred"
        if m := re.fullmatch(r"(test|show) cable-diagnostics tdr interface (\S+)", command):
            if m[1] == "test": return f"TDR test started on interface {m[2]}\nA TDR test can take a few seconds to run on an interface\nUse 'show cable-diagnostics tdr' to read the TDR results."
            ends = {"6": ["Normal", "Open", "Normal", "Normal"], "10": ["Open"] * 4}.get(m[2].rsplit("/", 1)[1], ["Normal"] * 4)
            return "TDR test last run on: March 01 00:04:08\n\nInterface Speed Local pair Pair length        Remote pair Pair status\n--------- ----- ---------- ------------------ ----------- --------------------\n" + "\n".join(f"{'Gi1/0/' + m[2].rsplit('/', 1)[1] + '   1000M' if i == 0 else '               '} Pair {p}     {12 if s == 'Open' else 0}    +/- 1  meters {'N/A   ' if s == 'Open' else 'Pair ' + p}      {s}" for i, (p, s) in enumerate(zip("ABCD", ends)))
        if m := re.fullmatch(r"show mac address-table address (\S+)", command): return "\n".join(line for line in DemoTransport.command(self, "show mac address-table").splitlines() if m[1] in line)
        if m := re.fullmatch(r"show ip arp (\S+)", command): return "Protocol  Address          Age (min)  Hardware Addr   Type   Interface\n" + ("Internet  10.0.10.77              4   00aa.bb00.0003  ARPA   Vlan10" if m[1] == "10.0.10.77" else "")
        if re.fullmatch(r"enable secret \S+", command): return ""
        if command == "show switch": return "Switch# Role Mac Address Priority Version State\n*1 Active 0000.0000.0001 15 V01 Ready"
        if command == "write memory": self.saved = self.running(); return "Building configuration...\n[OK]"
        if command == "show vstack config" and self.vstack is not None: return f" Role: Client (SmartInstall {'enabled' if self.vstack else 'disabled'})\n Vstack Director IP address: 0.0.0.0"
        if command in ("vstack", "no vstack") and self.vstack is not None: self.vstack = command == "vstack"; return ""
        if command in ("ip http server", "no ip http server"): self.web = command[:2] == "ip"; return ""
        if command == "no ip http secure-server": return ""
        if command in ("service password-encryption", "no service password-encryption"): self.scramble = command[:2] != "no"; return ""
        if command == "show ip ssh": return ("SSH Enabled - version 2.0" if self.keys else "SSH Disabled - version 1.99\n%Please create RSA keys to enable SSH (and of atleast 768 bits for SSH v2).") if self.crypto else "% Invalid input detected at '^' marker."
        if m := re.fullmatch(r"hostname (\S+)", command): self.host = m[1]; return ""
        if m := re.fullmatch(r"username (\S+) privilege 15 secret (\S+)", command): self.users[m[1]] = m[2]; return ""
        if m := re.fullmatch(r"ip domain-name (\S+)", command): self.domain = m[1]; return ""
        if re.fullmatch(r"ip (?:default-gateway|route 0\.0\.0\.0 0\.0\.0\.0) \S+", command): self.gateway = command; return ""
        if command.startswith("crypto key generate rsa ") and self.crypto: self.keys = True; return f"The name for the keys will be: {self.host}.{self.domain}\n\n% The key modulus size is 2048 bits\n% Generating 2048 bit RSA keys, keys will be non-exportable...\n[OK] (elapsed time was 1 seconds)"
        if command == "ip ssh version 2" and self.crypto: return ""
        if re.fullmatch(r"line (?:vty|con) [\d ]+", command): self.context = ("line", command); return ""
        if self.context and self.context[0] == "line" and command in ("login local", "transport input ssh"):
            if " " + command not in (lines := self.lines if "vty" in self.context[1] else self.console): lines.append(" " + command)
            return ""
        if m := re.fullmatch(r"interface (Vlan\d+)", command): self.context = ("svi", m[1]); return ""
        if self.context and self.context[0] == "svi" and command.startswith(("ip address ", "no shutdown")):
            if command != "no shutdown": self.addresses[self.context[1]] = command
            return ""
        if m := re.fullmatch(r"interface Port-channel(\d+)", command): self.bundles.setdefault(int(m[1]), Port("Port-channel" + m[1])); self.context = ("bundle", int(m[1])); return ""
        if m := re.fullmatch(r"no interface Port-channel(\d+)", command):
            for port in self.ports.values():
                if port.metadata.get("bundle") == int(m[1]): port.metadata.clear(); port.config["enabled"] = False  # as real switches do
            self.bundles.pop(int(m[1]), None); return ""
        if self.context and self.context[0] == "bundle" and (command == "no shutdown" or command.startswith("switchport ")):
            number = self.context[1]
            if command != "no shutdown":
                for port in [self.bundles[number]] + [p for p in self.ports.values() if p.metadata.get("bundle") == number]: port.config = parse_port(port.name, self.lines_of(port) + [command]).config
            return ""
        if self.context and self.context[0] == "port" and (m := re.fullmatch(r"channel-group (\d+) mode (\w+)", command)):
            port = self.ports[self.context[1]]
            shared = lambda p: [p.config[k] for k in ("mode", "access_vlan", "native_vlan", "allowed_vlans")]
            if int(m[1]) not in self.bundles: self.bundles[int(m[1])] = Port("Port-channel" + m[1], dict(port.config))
            elif shared(port) != shared(self.bundles[int(m[1])]): return "Command rejected: the port does not match the port-channel"
            port.metadata.update(bundle=int(m[1]), protocol=m[2]); return f"Creating a port-channel interface Port-channel {m[1]}\n"
        if self.context and self.context[0] == "port" and command == "no channel-group": self.ports[self.context[1]].metadata.clear(); return ""
        if m := re.fullmatch(r"no vlan (\d+)", command): self.vlans.pop(int(m[1]), None); return ""
        if command in ("terminal length 0", "terminal width 511", "configure terminal"): return ""
        if command in ("end", "exit"):
            self.context = None
            return ""
        if command.startswith("interface "):
            name = command.split(maxsplit=1)[1]
            if name not in self.ports: return "% Invalid interface"
            self.context = ("port", name)
            return ""
        if command.startswith("vlan "):
            number = int(command.split()[1])
            self.vlans.setdefault(number, f"VLAN{number:04}")
            self.context = ("vlan", number)
            return ""
        if self.context and self.context[0] == "vlan" and command.startswith("name "):
            self.vlans[self.context[1]] = command[5:]
            return ""
        if self.context and self.context[0] == "port":
            name = self.context[1]
            existing = config_blocks(self.running())[name]
            if command == "no description": self.ports[name].config["description"] = ""
            elif command == "no switchport voice vlan": self.ports[name].config["voice_vlan"] = 0
            elif command == "no switchport mode": self.ports[name].config["mode"] = "dynamic auto"
            elif command == "no spanning-tree portfast": self.ports[name].config["portfast"] = "default"
            elif command == "no spanning-tree bpduguard": self.ports[name].config["bpduguard"] = "default"
            else: self.ports[name] = parse_port(name, existing + [command])
            return ""
        return "% Invalid input detected at '^' marker."

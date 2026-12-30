"""Collect read-only answers from a device the app does not know, so support for it can be added. No GUI dependencies.

Nothing here changes a device: every command is in the lists below, and paging is answered rather than turned off.
"""
import platform
import re
import time
from . import __version__
from .console_probe import Cancelled, clean
from .report import redact
from .transport import console_state

SHOW = ("?", "show ?", "show version", "show system", "show running-config", "show interfaces status", "show interface status", "show vlan", "show mac address-table", "show lldp neighbors")
DISPLAY = ("?", "display ?", "display version", "display current-configuration", "display interface brief", "display vlan", "display mac-address", "display lldp neighbor brief")
UNIX = ("uname -a", "cat /etc/os-release", "cat /etc/version")  # a "?" typed in a Unix shell could run a program
PAGER = re.compile(r"(?:-+\s*\(?more\b[^\n]*|<-+ *more *-+>|press (?:any key|<?space>?)[^\n]*|\(q\)uit[^\n]*|more: *<space>[^\n]*|--more--[^\n]*)$", re.I)
QUIET, LIMIT, SIZE = 2.5, 90, 400_000

# First match wins, so names that appear inside others come later.
BRANDS = tuple((re.compile(pattern, re.I), name) for pattern, name in (
    (r"Adaptive Security Appliance|\bciscoasa\b", "Cisco ASA firewall"), (r"\bPLANET\b.*(?:Technology|Switch)|(?:\b|PLANET)(?:WGSW|SGS|GS|IGS|GSW|MGSW|XGS|FGSW)-\d{4,}", "Planet switch"),
    (r"NETGEAR|ProSAFE", "Netgear switch"), (r"EdgeSwitch", "Ubiquiti EdgeSwitch"), (r"EdgeOS|EdgeRouter", "Ubiquiti EdgeRouter"), (r"VyOS|Vyatta", "VyOS router"),
    (r"PowerConnect|Dell (?:EMC )?Networking N\d", "Dell PowerConnect or N-series switch"), (r"Force10|Dell (?:EMC )?(?:Networking|Application) (?:OS|Software)|FTOS", "Dell Force10 switch"),
    (r"D-Link|\b(?:DGS|DES|DXS)-\d{4}", "D-Link switch"), (r"Zy(?:XEL|NOS)", "Zyxel switch"), (r"Allied ?Telesis|AlliedWare", "Allied Telesis switch"),
    (r"Enterasys", "Enterasys switch"), (r"\bVOSS\b|VSP Operating System", "Extreme VOSS switch"), (r"Avaya|Nortel|Ethernet Routing Switch", "Avaya or Nortel switch"),
    (r"TRENDnet", "TRENDnet switch"), (r"Linksys", "Linksys switch"), (r"Edge-?[Cc]ore|Accton", "Edgecore switch"), (r"Lenovo|BLADE Network", "Lenovo switch"),
    (r"ScreenOS|NetScreen", "Juniper ScreenOS firewall"), (r"WatchGuard|Fireware", "WatchGuard firewall")))


def guess(text):
    """The likely brand, or an empty string. This only labels a report; it never chooses commands that change anything."""
    return next((name for pattern, name in BRANDS if pattern.search(text)), "")


def last_line(text): return text.rstrip(" ").rsplit("\n", 1)[-1].strip()


class Survey:
    """Reads by waiting for the prompt to return, or for silence, so it needs no knowledge of the device."""
    def __init__(self, transport, progress=lambda text: None):
        self.transport, self.progress, self.prompt = transport, progress, ""

    def exchange(self, text, limit=LIMIT):
        port = self.transport.serial
        port.reset_input_buffer(); port.write(text.encode("ascii") + b"\r")
        output, start = "", time.monotonic(); last = start
        while time.monotonic() - start < limit and len(output) < SIZE:
            if self.transport.stopped.is_set(): raise Cancelled("Stopped.")
            chunk = port.read(max(1, port.in_waiting))
            if chunk: output, last = clean(output + chunk.decode("utf-8", errors="replace")), time.monotonic(); continue
            if PAGER.search(last_line(output)):
                output = output.rstrip(" ").rpartition("\n")[0] + "\n"; port.write(b" "); last = time.monotonic(); continue
            if self.prompt and last_line(output) == self.prompt and time.monotonic() - last > 0.25: break
            if time.monotonic() - last > QUIET: break
        else: output += "\n(cut short)"; port.write(b"\x03")
        return output

    def settle(self):
        """Find the prompt, and refuse anywhere that typed text could be taken as an answer."""
        output = self.exchange(""); line = last_line(output)
        if not line: raise RuntimeError("The device did not answer. Check that it is on and the cable is seated.")
        if console_state(output)[0] in ("username", "password", "newpass", "setup", "gate", "config") or not re.search(r"[>#$%\]]$", line):
            raise RuntimeError("The device is not waiting at a command prompt, so nothing was sent. Log in with the live terminal first, then try again.")
        self.prompt = line

    def run(self):
        """[(command, answer)]. Stops before the next command if the prompt is no longer a safe one."""
        answers = []
        self.settle()
        shell = console_state(self.prompt)[0] == "shell" or re.search(r"[~/$%]", self.prompt)
        commands = UNIX if shell else DISPLAY if re.fullmatch(r"<[^>]+>", self.prompt) else SHOW
        for number, command in enumerate(commands, 1):
            self.progress(f"Reading {number} of {len(commands)}: {command}")
            output = self.exchange(command)
            answers.append((command, output.strip()))
            if last_line(output) != self.prompt:
                try: self.settle()  # "show ?" leaves its words behind, and some names count commands
                except RuntimeError as error: answers.append(("(stopped)", str(error))); break
        return answers


def collect(transport, progress=lambda text: None):
    """Open the port, log in if needed, ask the read-only questions and close the port."""
    try:
        try: transport.connect()
        except RuntimeError:
            if not transport.surveyable or transport.stopped.is_set(): raise
            transport._open()  # its prompt is unfamiliar, but the survey does not need to know it
        return Survey(transport, progress).run()
    finally: transport.close()


def compose(answers, baud, note=""):
    """Text the user can read and change before sharing."""
    body = "\n".join(answer for _, answer in answers)
    lines = ["Network Provisioning Studio: details of a device that is not supported yet", "", "Exact model on the label", note or "(type it here)", "",
             f"Looks like: {guess(body) or 'unknown'}", f"Console speed: {baud}", f"App version: {__version__}", platform.platform()]
    for command, answer in answers: lines += ["", "=" * 60, "> " + command, answer or "(no answer)"]
    return redact("\n".join(lines)) + "\n"

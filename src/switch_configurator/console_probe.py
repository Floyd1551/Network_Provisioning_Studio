"""Find a console's speed. Listens before transmitting so a booting device is not disturbed."""
from dataclasses import dataclass
import re
import time

BAUDS = (9600, 115200, 38400, 19200, 57600)
QUIET = 0.25
# Ctrl+U discards characters a wrong-speed attempt may have left on the device's input line.
WAKE = b"\x15\r"


class Cancelled(Exception):
    """The user stopped the attempt; not a device fault."""


@dataclass
class Detected:
    baud: int
    data: bytes
    prompted: bool


def erase(text):
    """Carry out backspaces. PLANET switches rub out and retype each command, and rub out their page marker."""
    if "\b" not in text: return text
    kept = []
    for char in text:
        if char != "\b": kept.append(char)
        elif kept and kept[-1] != "\n": kept.pop()
    return "".join(kept)


def plain(text):
    """Text without terminal codes. Stepping left becomes backspaces, because devices do it only to rub something out."""
    text = re.sub(r"\x1b\[(\d{0,3})D", lambda step: "\b" * int(step[1] or 1), text).replace("\x1bE", "\n")  # ProCurve starts a new line with ESC E
    return re.sub(r"\x1b(?:\[[0-9;?]*[A-Za-z]|[=>78Z])", "", text).replace("\r", "").replace("\x07", "")


def clean(text): return erase(plain(text))


def readable(data):
    """True only for real console text. A wrong speed yields high-bit bytes, NULs or a few stray characters."""
    text = clean(data.decode("latin-1"))
    if not text.strip(): return False
    if re.search(r"\n[$#] $", text) and not text.strip("$# \n"): return True  # a bare Linux prompt on its own line
    printable = sum(c in "\n\t\b" or " " <= c <= "~" for c in text)
    if printable / len(text) < 0.95: return False
    text = text.strip()
    return len(text) >= 12 or (len(text) >= 2 and text[-1] in "#>$%:?]")


def collect(serial, limit, cancelled=lambda: False):
    """Read until the line goes quiet after some data, or the limit passes."""
    end = time.monotonic() + limit
    data, last = b"", None
    while (now := time.monotonic()) < end:
        if cancelled(): raise Cancelled("Connection attempt cancelled.")
        chunk = serial.read(max(1, serial.in_waiting))
        if chunk: data, last = data + chunk, now
        elif last is not None and now - last >= QUIET: break
    return data


def detect_baud(serial, preferred=None, progress=lambda text: None, cancelled=lambda: False, listen=0.3, reply=1.2):
    order = ([preferred] if preferred else []) + [baud for baud in BAUDS if baud != preferred]
    for baud in order:
        if cancelled(): raise Cancelled("Connection attempt cancelled.")
        progress(f"[stage] Finding the console speed… trying {baud}")
        serial.baudrate = baud
        serial.reset_input_buffer()
        data = collect(serial, listen, cancelled)
        if readable(data): return Detected(baud, data, False)
        if len(data) > 16: continue  # Something is talking at another speed; do not type into it.
        serial.write(WAKE)
        data = collect(serial, reply, cancelled)
        if not data and not cancelled():  # Consoles that sense the speed themselves can swallow the first Enter.
            serial.write(b"\r")
            data = collect(serial, reply / 2, cancelled)
        if readable(data): return Detected(baud, data, True)
    return None

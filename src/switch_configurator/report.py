"""A local log of what went wrong, and a problem report without passwords. Nothing is sent anywhere. No GUI dependencies."""
import faulthandler
import logging
from logging.handlers import RotatingFileHandler
import platform
import re
import sys
import threading
from pathlib import Path
from . import __version__

LOG = logging.getLogger("switch_configurator")
LOG.addHandler(logging.NullHandler())
HIDDEN = "(hidden)"
BLOCK = re.compile(r"-----BEGIN [^-\n]+-----.*?(?:-----END [^-\n]+-----|\Z)|^[ \t]*certificate (?:self-signed|ca)?[ \t]*[0-9A-Fa-f ]*\n.*?^[ \t]*quit\b", re.S | re.M)
RULES = (
    # The rest of the line goes, because the secret can be any word on it.
    (re.compile(r"(?im)((?:\b|[-_])(?:password|passwd|passphrase|secret|psk|pre-shared-key|preshared-key|wpa-psk|private-key|privatekey|key-string|api-?key|auth(?:entication)?-key|encrypted-password|md5-key|credentials?|token|psksecret|passwordx?|key)\b(?!\s+(?:generate|chain|config-key)\b)[\"']?[ \t]*[:=]?[ \t]*)(?=\S)[^\r\n]+"), r"\1" + HIDDEN),
    (re.compile(r"(?im)(\bcommunity(?:-map|-string|-name)?[ \t]*[:=]?[ \t]*)(?=\S)[^\r\n]+"), r"\1" + HIDDEN),
    (re.compile(r"(?im)(\bsnmp-server (?:host|user)[ \t]+\S+)[^\r\n]+"), r"\1 " + HIDDEN),
    (re.compile(r"(?im)(\b(?:neighbor \S+ |radius-server |tacacs-server |ntp )?(?:cipher|simple|hash|irreversible-cipher|authentication (?:text|md5|message-digest))[ \t]+)\S[^\r\n]*"), r"\1" + HIDDEN),
    (re.compile(r"\$(?:1|5|6|8|9|14|2[aby]|sha512|sha1)\$[^\s\"';]+"), HIDDEN),
    (re.compile(r"(?i)\bENC\s+[A-Za-z0-9+/=]{8,}"), HIDDEN),
    (re.compile(r"\b[0-9a-fA-F]{32,}\b"), HIDDEN),
)


def redact(text):
    """Remove passwords, keys and communities. It removes too much rather than too little."""
    text = BLOCK.sub(HIDDEN, text)
    for pattern, replacement in RULES: text = pattern.sub(replacement, text)
    return text


class Plain(logging.Formatter):
    def format(self, record): return redact(super().format(record))


def install(folder, notify=lambda: None):
    """Keep a small rotating log, and record errors that nothing else handled."""
    folder = Path(folder) / "logs"; folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / "app.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(Plain("%(asctime)s %(levelname)s %(message)s"))
    for old in list(LOG.handlers): LOG.removeHandler(old); old.close()
    LOG.addHandler(handler); LOG.setLevel(logging.INFO); LOG.propagate = False
    def record(kind, error, trace):
        if issubclass(kind, KeyboardInterrupt): return
        LOG.error("Unexpected error", exc_info=(kind, error, trace))
        notify()
    sys.excepthook = record
    threading.excepthook = lambda args: args.exc_type is not SystemExit and record(args.exc_type, args.exc_value, args.exc_traceback)
    crash = open(folder / "crash.log", "a", encoding="utf-8")  # stays open: it is written while the program is failing
    faulthandler.enable(crash); install.crash = crash
    LOG.info("Started version %s on %s, Python %s", __version__, platform.platform(), platform.python_version())
    return folder


def tail(path, size):
    try:
        with open(path, "rb") as file:
            file.seek(0, 2); file.seek(max(0, file.tell() - size))
            return file.read().decode("utf-8", errors="replace")
    except OSError: return ""


def compose(folder, transcript="", device=None, connection="", happened=""):
    """Everything useful for finding a fault, as text the user can read and change before sharing."""
    lines = ["Network Provisioning Studio problem report", "", "What happened", happened.strip() or "(describe it here)", "",
             "Program", f"Version {__version__}", platform.platform(), f"Python {platform.python_version()}", "", "Device"]
    if device is None: lines.append("None connected")
    else: lines += [f"{title}: {value}" for title, value in (("System", getattr(device, "platform", "")), ("Model", getattr(device, "model", "")), ("Firmware", getattr(device, "version", ""))) if value]
    if connection: lines.append("Connection: " + connection)
    logs = Path(folder) / "logs"
    for title, text in (("Program log", tail(logs / "app.log", 30_000)), ("Crash log", tail(logs / "crash.log", 10_000)), ("Session", transcript[-120_000:])):
        lines += ["", title, text.strip() or "(empty)"]
    return redact("\n".join(lines)) + "\n"

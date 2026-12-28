"""Explicit platform registry. Unknown hardware is never treated as Cisco."""
from .base import CiscoIOS
from .cli import EOS, NXOS, ArubaCX, DellOS10, JetStream
from .extreme import ExtremeEXOS
from .junos import JunosELS
from . import library
from ..provisioning.console import PROBES

DRIVERS = {cls.id: cls for cls in (CiscoIOS, EOS, ArubaCX, JunosELS, ExtremeEXOS, DellOS10, JetStream, NXOS)}
EQUIPMENT = {}  # wireless controllers, power strips and other devices without a switch front panel
CLASSIC = ("show version", "show system-info")


def register(cls):
    if cls.id in DRIVERS or cls.id in EQUIPMENT: raise ValueError(f"{cls.id} is already provided")
    (DRIVERS if cls.kind == "switch" else EQUIPMENT)[cls.id] = cls


for _entry in library.built_in(): register(_entry)


def load_libraries(folder):
    """Add the user's own libraries. Returns a message for each file that could not be used."""
    problems = []
    for path in sorted(folder.glob("*.toml")) if folder.is_dir() else ():
        try: register(library.load(path))
        except ValueError as error: problems.append(str(error) if path.name in str(error) else f"{path.name}: {error}")
    return problems


def everything(): return DRIVERS | EQUIPMENT


def probes(style=None):
    """Read-only commands that identify a device showing this kind of prompt."""
    style = style or "hash"
    extra = [cls.version_command for cls in everything().values() if cls.prompt == style]
    return tuple(dict.fromkeys((CLASSIC if style in ("hash", "junos", "exos") else ()) + tuple(extra) + PROBES.get(style, ())))


def conceal(command, output):
    """Hide secrets in an identity probe's answer, before the platform is known."""
    for cls in everything().values():
        if cls.prompt and cls.version_command == command: output = cls().conceal(output)
    return output


def get_driver(driver_id):
    try: return everything()[driver_id]()
    except KeyError: raise ValueError(f"Unsupported platform: {driver_id}") from None


def identify(output, command=None):
    """Libraries are matched only against their own identity command, because other output may name them."""
    matches = [cls() for cls in everything().values() if (not cls.prompt or cls.version_command == command) and cls().matches(output)]
    if len(matches) > 1: raise ValueError("Ambiguous platform identity. Select a platform explicitly.")
    return matches[0] if matches else None

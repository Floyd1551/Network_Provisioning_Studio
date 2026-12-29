"""Switch-wide settings the health check can correct on Cisco IOS / IOS-XE. No GUI dependencies.

Each is either safe (True) or not (False). None means this switch does not have it, or it was not read.
"""
from dataclasses import dataclass
import re

SMART_INSTALL = "show vstack config"


@dataclass(frozen=True)
class Setting:
    title: str
    safe: str  # the command that makes it safe
    other: str  # and the one that puts it back
    done: str
    undone: str


SETTINGS = {
    "smart_install": Setting("Smart Install", "no vstack", "vstack", "turned off", "turned on"),
    "http": Setting("Web page without encryption", "no ip http server", "ip http server", "turned off", "turned on"),
    "https": Setting("Web page with encryption", "no ip http secure-server", "ip http secure-server", "turned off", "turned on"),
    "password_encryption": Setting("Passwords in the configuration", "service password-encryption", "no service password-encryption", "scrambled", "no longer scrambled when they are set"),
}


def read(running):
    has = lambda line: bool(re.search(rf"(?m)^{line}\s*$", running))
    return {"http": not has("ip http server"), "https": not has("ip http secure-server"), "password_encryption": has("service password-encryption")}


def smart_install(output, refused):
    """Cisco's advisory: only the words "SmartInstall enabled" show that a client is on."""
    if refused or not re.search(r"(?i)\brole\s*:", output) or re.search(r"(?i)role\s*:\s*director", output): return None
    return not re.search(r"(?i)smart\s*install enabled", output)


def validate(changes, device):
    for key, value in changes.system.items():
        if key not in SETTINGS or not isinstance(value, bool) or device.driver_id != "cisco_ios": raise ValueError(f"{device.platform}: this switch-wide setting cannot be changed here.")


def commands(changes): return [SETTINGS[key].safe if value else SETTINGS[key].other for key, value in changes.system.items()]


def verify(changes, after): return [f"{SETTINGS[key].title}: the switch still has the earlier setting" for key, value in changes.system.items() if after.system.get(key) is not value]


def words(key, value): return f"{SETTINGS[key].title}: {SETTINGS[key].done if value else SETTINGS[key].undone}"

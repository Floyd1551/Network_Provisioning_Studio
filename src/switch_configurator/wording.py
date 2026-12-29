"""Settings and states in plain words, for the screen, the history and the binder. No GUI dependencies."""
from datetime import datetime, timezone

STATES = {"connected": "Up", "notconnect": "No link", "disabled": "Turned off", "err-disabled": "Stopped by an error"}
LABELS = {"description": "Description", "enabled": "Port", "mode": "Mode", "access_vlan": "VLAN", "voice_vlan": "Voice VLAN", "native_vlan": "Native VLAN",
          "allowed_vlans": "Allowed VLANs", "poe": "Power (PoE)", "speed": "Speed", "duplex": "Duplex", "portfast": "PortFast", "bpduguard": "BPDU Guard"}


def plain(key, value, vlans):
    """One setting in words."""
    if key == "enabled": return "Turned on" if value else "Turned off"
    if key == "voice_vlan" and not value: return "None"
    if key in ("access_vlan", "voice_vlan", "native_vlan"): return f"{value} {vlans.get(value, '')}".strip()
    return str(value).capitalize() if key != "description" else value or "None"


def when(stamp):
    """A stored time such as 20261229T155425Z, in this computer's time zone."""
    try: return datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone().strftime("%d %b %Y, %H:%M")
    except ValueError: return stamp


def plural(count, word): return f"{count} {word}{'s' * (count != 1)}"

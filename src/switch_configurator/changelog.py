"""What a recorded change did, in plain words. No GUI dependencies."""
import json
from pathlib import Path
from .hardening import SETTINGS, words
from .panel_layout import short
from .wording import LABELS, plain


def listed(names):
    names = [short(n) for n in names]
    return ", ".join(names[:12]) + (f" and {len(names) - 12} more" if len(names) > 12 else "")


def describe(path, status=""):
    """One line for each thing that changed."""
    folder = Path(path)
    try: data = json.loads((folder / "intent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError): data = {}
    if "driver" not in data or not all(isinstance(patch, dict) for patch in data.get("ports", {}).values()): data = {}  # routers and firewalls record theirs differently
    if status == "saved to startup": return ["Settings written to memory."]
    if status.startswith("save to startup"): return ["Writing to memory was not confirmed."]
    lines, before = [], data.get("before", {})
    names = {int(n): v for n, v in data.get("vlans", {}).items()}
    for number, name in names.items():
        old = before.get("vlans", {}).get(str(number))
        lines.append(f"VLAN {number} renamed from {old} to {name}." if old else f"VLAN {number} {name} created.")
    lines += [f"VLAN {number} removed." for number in data.get("removed", ())]
    for number, patch in data.get("bundles", {}).items():
        old = before.get("bundles", {}).get(number)
        if patch.get("ports") == []: lines.append(f"Bundle {number} taken apart: {listed(old['ports']) if old else 'its ports'}.")
        elif not old: lines.append(f"Bundle {number} made from {listed(patch.get('ports', ()))}.")
        else: lines.append(f"Bundle {number} changed: " + ", ".join(f"ports {listed(v)}" if k == "ports" else f"{LABELS.get(k, k)} {plain(k, v, names)}" for k, v in patch.items()) + ".")
    lines += [words(key, value) + "." for key, value in data.get("system", {}).items() if key in SETTINGS]
    alike = {}
    for port, patch in data.get("ports", {}).items():
        old = before.get("ports", {}).get(port, {})
        said = []
        for key, value in patch.items():
            title, new = LABELS.get(key, key), plain(key, value, names)
            was = plain(key, old[key], names) if key in old else None
            if key == "enabled": said.append("turned on" if value else "turned off")
            elif was == new: continue
            else: said.append(f"{title} {'changed from ' + was + ' to ' if was not in (None, 'None', 'Default') else 'set to '}{new}")
        alike.setdefault("; ".join(said) or "no difference", []).append(port)
    lines += [f"{listed(ports)}: {said}." for said, ports in alike.items()]
    if not lines:
        try: commands = (folder / "commands.txt").read_text(encoding="utf-8")
        except OSError: commands = ""
        lines = ["First-time setup: name, address and login."] if "\nhostname " in commands and "\nusername " in commands else ["Settings sent. The exact commands are in the backup folder."]
    if status.startswith("failed"): lines.insert(0, "This did not finish cleanly, so only part of it may have been applied.")
    if status == "applying": lines.insert(0, "The app was closed or stopped before the result was known.")
    return lines

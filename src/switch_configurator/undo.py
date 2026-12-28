"""Work out the changes that put a switch back as it was before one recorded change. No GUI dependencies."""
import json
from pathlib import Path
from .model import ChangeSet
from .vendors import get_driver


def record(path):
    try: return json.loads((Path(path) / "intent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError): return {}


def possible(path):
    """Why this change cannot be undone here, or an empty text."""
    data = record(path)
    if not data.get("ports") and not data.get("vlans"): return "Nothing on the switch's ports or VLANs was changed here."
    if "before" not in data: return "This change was made before undo was added, or on a device whose changes cannot be undone here. Its backup is still in the folder."
    if "after" not in data: return "The result of this change was never read, so it cannot be undone safely. Its backup is still in the folder."
    return ""


def reverse(path, device):
    """Returns the changes to review and notes about anything that will stay as it is."""
    reason, data = possible(path), record(path)
    if reason: raise ValueError(reason)
    if (data["driver"], data["hostname"], data["model"]) != (device.driver_id, device.hostname, device.model):
        raise ValueError(f"This change was made on {data['hostname']} ({data['model']}). Connect to that device first.")
    before, after, changes, notes = data["before"], data["after"], ChangeSet(), []
    for number, name in before["vlans"].items():
        number = int(number); made = after["vlans"].get(str(number)); now = device.vlans.get(number)
        if made == name or now == name: continue
        if now != made: notes.append(f"VLAN {number} was changed again later, so it is left alone.")
        elif name is not None: changes.vlans[number] = name
        elif device.driver_id == "cisco_ios": changes.removed.append(number)
        else: notes.append(f"VLAN {number} was created by this change and stays. Delete it in Raw console if you do not want it.")
    for port, old in before["ports"].items():
        made, now = after["ports"].get(port), device.ports.get(port)
        if made is None or now is None: notes.append(f"{port} is missing, so it is left alone."); continue
        patch = {}
        for key, value in old.items():
            if made[key] == value or now.config[key] == value: continue
            if now.config[key] != made[key]: notes.append(f"{port}: {key.replace('_', ' ')} was changed again later, so it is left alone."); continue
            trial = ChangeSet({port: {key: value}}, dict(changes.vlans))
            try:
                if key == "mode": trial.ports[port] |= {k: old[k] for k in ("portfast",) if old[k] in ("default", "enabled", "disabled")}
                trial.validate(device)
            except (ValueError, TypeError): notes.append(f"{port}: {key.replace('_', ' ')} was {value!r}, which cannot be set here."); continue
            patch[key] = value
        if patch: changes.ports[port] = patch
    for number in list(changes.removed):
        try: ChangeSet(changes.ports, {}, [number]).validate(device)
        except ValueError as error: changes.removed.remove(number); notes.append(f"{error} It stays.")
    if not changes: raise ValueError("There is nothing to undo. " + (" ".join(notes) or "The switch already has its earlier settings."))
    get_driver(device.driver_id).commands(changes, device)  # refuse now rather than after the user has staged it
    return changes, notes

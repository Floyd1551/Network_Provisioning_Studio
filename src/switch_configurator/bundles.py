"""Port bundles (LACP, EtherChannel, port channel): several cables to the same device used as one link. No GUI dependencies.

A staged bundle is a patch: "ports" names every member, an empty list takes the bundle apart, and the VLAN keys set what it carries.
"""
import re
from .model import Bundle, natural_key, vlan_set

VLAN_KEYS = ("mode", "access_vlan", "native_vlan", "allowed_vlans")
KEYS = {"ports", "protocol", *VLAN_KEYS}
PROTOCOLS = ("active", "passive", "on", "desirable", "auto")
LIMIT = 8


def carried(config): return {key: config[key] for key in (("mode", "access_vlan") if config["mode"] == "access" else ("mode", "native_vlan", "allowed_vlans"))}


def member_of(device, name): return next((b for b in device.bundles.values() if name in b.ports), None)


def next_number(device, changes):
    """The lowest number that nothing uses; small switches allow only a few."""
    return next(n for n in range(1, 4097) if n not in device.bundles and n not in changes.bundles)


def wanted(device, number, patch):
    """The bundle as it will be: its members, and what it carries."""
    old = device.bundles.get(number)
    config = (dict(old.config) if old else dict(mode="", access_vlan=1, native_vlan=1, allowed_vlans="none")) | {k: v for k, v in patch.items() if k in VLAN_KEYS}
    return list(patch.get("ports", old.ports if old else ())), config


def moves(device, changes):
    """Ports that join a bundle and ports that leave one, each with its number."""
    joining, leaving = {}, {}
    for number, patch in changes.bundles.items():
        before = device.bundles[number].ports if number in device.bundles else []
        after = patch.get("ports", before)
        joining |= {name: number for name in after if name not in before}
        leaving |= {name: number for name in before if name not in after}
    return joining, leaving


def touched(device, changes):
    """Every port whose link a staged bundle can interrupt."""
    names = {name for number, patch in changes.bundles.items() for name in (*patch.get("ports", ()), *(device.bundles[number].ports if number in device.bundles else ()))}
    return sorted(names & device.ports.keys(), key=natural_key)


def validate(changes, device):
    if changes.bundles and not device.bundle_edits: raise ValueError(f"{device.platform}: port bundles cannot be set up here yet.")
    joining, leaving = moves(device, changes)
    seen = set()
    for number, patch in changes.bundles.items():
        old, (names, config) = device.bundles.get(number), wanted(device, number, patch)
        title = old.name if old else f"Bundle {number}"
        if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= 4096 or not patch or set(patch) - KEYS: raise ValueError("Unsupported bundle change.")
        if old and not old.manageable: raise ValueError(f"{title} is routed or has settings this app does not cover, so it can only be viewed.")
        if len(set(names)) != len(names) or set(names) & seen: raise ValueError("A port can be in only one bundle.")
        seen |= set(names)
        if not names:
            if not old or set(patch) != {"ports"}: raise ValueError(f"{title} has no ports.")
        elif not old and len(names) < 2: raise ValueError("Select at least two ports to bundle.")
        if len(names) > LIMIT: raise ValueError(f"A bundle can use at most {LIMIT} ports.")
        if patch.get("protocol", "active") not in PROTOCOLS: raise ValueError("Unsupported bundle protocol.")
        for name in names:
            port = device.ports.get(name)
            if port is None or not re.fullmatch(device.interface_pattern, name): raise ValueError(f"{name} is not a port of this switch.")
            if name in joining and not port.manageable: raise ValueError(f"{name} is already in a bundle, is routed, or has settings this app does not cover.")
            clash = set(changes.ports.get(name, {})) & {*VLAN_KEYS, "voice_vlan", "portfast"}
            if clash: raise ValueError(f"{name}: a port in a bundle uses the bundle's VLANs. Discard the separate {', '.join(sorted(clash)).replace('_', ' ')} change first.")
        for what, values in (("kind", {re.match(r"\D*", n)[0] for n in names}), ("speed", {after(device, changes, n, "speed") for n in names}), ("duplex", {after(device, changes, n, "duplex") for n in names})):
            if len(values) > 1: raise ValueError(f"{title}: every port must have the same {what}. These have {' and '.join(sorted(map(str, values)))}.")
        if not names: continue
        if config["mode"] not in ("access", "trunk"): raise ValueError(f"{title}: choose access or trunk mode.")
        extra = set(patch) & set(VLAN_KEYS) - set(carried(config))
        if extra: raise ValueError(f"{title}: {', '.join(sorted(extra)).replace('_', ' ')} does not apply in {config['mode']} mode.")
        vlan = config["access_vlan" if config["mode"] == "access" else "native_vlan"]
        if vlan not in device.vlans and vlan not in changes.vlans or vlan in changes.removed: raise ValueError(f"VLAN {vlan} must exist or be staged for creation.")
        if config["mode"] == "trunk": vlan_set(config["allowed_vlans"])
    for name, number in leaving.items():
        if device.ports[name].metadata.get("fixed"): raise ValueError(f"{name} is routed or uses a template, so it cannot leave its bundle here.")
    return leaving


def after(device, changes, name, key): return (device.ports[name].config | changes.ports.get(name, {}))[key]


def read(device_ports, sections, status, name_pattern, parse):
    """The bundles in a Cisco-style configuration. parse reads one interface's lines."""
    found = {}
    for title, lines in sections.items():
        match = re.fullmatch(name_pattern, title)
        if not match: continue
        number, port = int(match[1]), parse(title, lines)
        row = re.search(rf"(?im)^\s*(?:Po|Port-channel){number}\s.*?\s(connected|notconnect|disabled|err-?disabled|inactive|suspended|noOperMem)\s", status)
        foreign = [l for l in lines if l == "no switchport" or l.startswith(("ip address", "vpc ", "mlag ", "fex ", "switchport mode dot1q", "switchport mode fex", "switchport mode private"))]
        members = [name for name, p in device_ports.items() if p.metadata.get("bundle") == number]
        protocol = next((device_ports[n].metadata["protocol"] for n in members), "active")
        found[number] = Bundle(number, title, members, {key: port.config[key] for key in VLAN_KEYS}, protocol, {"errdisabled": "err-disabled", "noopermem": "notconnect"}.get(row[1].lower(), row[1].lower()) if row else "unknown", port.manageable and not foreign)
    return found


def lines_for(config, field, dot1q=False):
    result = []
    for key, value in config.items():
        if key == "mode" and value == "trunk" and dot1q: result.append("switchport trunk encapsulation dot1q")
        result.append(field(key, value))
    return result


def commands(changes, device, title, field):
    """(first, last): ports leave their bundles before anything else changes, and join after it. field words one port setting."""
    joining, leaving = moves(device, changes)
    first, last = [], []
    dot1q = {name for name, port in device.ports.items() if port.metadata.get("encapsulation") == "negotiate"}
    for number, patch in changes.bundles.items():
        old, (names, config) = device.bundles.get(number), wanted(device, number, patch)
        gone = [n for n, which in leaving.items() if which == number]
        for name in gone:
            # What a port keeps after leaving differs by system, so it is told to carry what the bundle carried.
            kept = {k: v for k, v in (carried(old.config) if old.config["mode"] in ("access", "trunk") else {}).items() if "mode" not in changes.ports.get(name, {})}
            first += [f"interface {name}", "no channel-group", *lines_for(kept, field, name in dot1q), "exit"]
        if not names: first.append(f"no interface {old.name}"); continue
        settings = carried(config)
        added, protocol = [n for n in names if joining.get(n) == number], patch.get("protocol", old.protocol if old else "active")
        if added and device.driver_id == "cisco_nxos" and protocol in ("active", "passive") and not re.search(r"(?m)^feature lacp\s*$", device.running) and "feature lacp" not in last: last.append("feature lacp")
        for name in added:
            port = device.ports[name].config
            last.append(f"interface {name}")
            if port.get("voice_vlan"): last.append(field("voice_vlan", 0))
            if port.get("portfast") == "enabled": last.append(field("portfast", "default"))
            last += [*lines_for(settings, field, name in dot1q), f"channel-group {number} mode {protocol}", "exit"]
        changed = settings if not old else settings if patch.get("mode", old.config["mode"]) != old.config["mode"] else {k: v for k, v in settings.items() if k in patch}
        if changed: last += [f"interface {old.name if old else title + str(number)}", *lines_for(changed, field, bool(set(names) & dot1q)), *([] if old else ["no shutdown"]), "exit"]
    return first, last


def verify(changes, after_device):
    problems = []
    for number, patch in changes.bundles.items():
        now = after_device.bundles.get(number)
        if patch.get("ports") == []:
            if now: problems.append(f"{now.name}: still present")
            continue
        if not now: problems.append(f"Bundle {number}: missing after deployment"); continue
        if "ports" in patch and set(patch["ports"]) != set(now.ports): problems.append(f"{now.name}: expected {', '.join(patch['ports'])}, read {', '.join(now.ports) or 'no ports'}")
        for key in set(patch) & set(VLAN_KEYS):
            same = vlan_set(now.config[key]) == vlan_set(patch[key]) if key == "allowed_vlans" else now.config[key] == patch[key]
            if not same: problems.append(f"{now.name} {key}: expected {patch[key]!r}, read {now.config[key]!r}")
    return problems


def summary(patch, device, number):
    """One staged bundle in words."""
    old = device.bundles.get(number)
    if patch.get("ports") == []: return f"{old.name}: taken apart into {', '.join(old.ports) or 'no ports'}"
    names, config = wanted(device, number, patch)
    vlans = f"VLAN {config['access_vlan']}" if config["mode"] == "access" else f"trunk, native VLAN {config['native_vlan']}, allowed {config['allowed_vlans']}"
    return f"{old.name if old else f'New bundle {number}'}: {', '.join(names)}; {vlans}"

"""Move the settings of one switch to another, also of another brand. No GUI dependencies.

The old switch does not have to work or be connected: what was last read from it is enough. The result is an ordinary
set of staged changes, worded by the new switch's own driver, reviewed and undone like any other.
"""
import re
from .bundles import VLAN_KEYS, carried
from .model import ChangeSet, natural_key, offered
from .panel_layout import layout, short
from .vendors import get_driver
from .wording import plural

LEFTOVERS = (("static routes", r"^ip route "), ("routing protocols", r"^router "), ("access lists", r"^(?:ip )?access-list "), ("logins and passwords", r"^(?:username |enable (?:secret|password)|aaa )"),
             ("monitoring (SNMP)", r"^snmp-server "), ("a DHCP server", r"^ip dhcp pool "), ("traffic priorities (QoS)", r"^(?:class-map|policy-map|mls qos)"), ("spanning tree priorities", r"^spanning-tree vlan \S+ (?:priority|root)"),
             ("port security", r"^\s+switchport port-security"), ("network login on ports (802.1X)", r"^\s+(?:dot1x |authentication )"), ("storm control", r"^\s+storm-control "))


def basics(running):
    """What a replacement needs to know besides ports and VLANs. Names what is left behind, never its content."""
    home = re.search(r"(?m)^interface [Vv]lan ?(\d+)\s*\n(?:[ \t][^\n]*\n)*?[ \t]+ip address \d", running)
    gateway = re.search(r"(?m)^ip (?:default-gateway|route 0\.0\.0\.0 0\.0\.0\.0) (\d+\.\d+\.\d+\.\d+)", running)
    left = [name for name, pattern in LEFTOVERS if re.search("(?m)" + pattern, running)]
    addresses = len(re.findall(r"(?m)^interface [Vv]lan[^\n]*\n(?:[ \t][^\n]*\n)*?[ \t]+ip address \d", running))
    if addresses > 1: left.append(f"addresses in {addresses} VLANs")
    return {"vlan": int(home[1]) if home else 1, "gateway": gateway[1] if gateway else "", "left": left}


def sources(store, device):
    """Switches that can be replaced: everything read before, except the connected one."""
    def same(r):
        mine, theirs = set(connected_serials(device)), set(r.get("serials", ()))
        return bool(mine & theirs) if mine and theirs else (r["name"], r["model"]) == (device.hostname, device.model)
    return [r for r in store.records() + store.setting("former", []) if r.get("ports") and not same(r)]


def connected_serials(device):
    from .binder import serials
    return serials(device)


def bundled(record): return {name: b for b in record["bundles"] for name in b["ports"]}


def in_use(record):
    members = bundled(record)
    return [p["name"] for p in record["ports"] if p["status"] == "connected" or p["neighbors"] or p["name"] in members]


def configured(record):
    return [p["name"] for p in record["ports"] if p["config"]["description"] or not p["config"]["enabled"] or p["config"]["mode"] == "trunk" or p["config"]["access_vlan"] not in (1, None)]


def places(names, driver):
    """{port: (which switch of a stack, whether it is an uplink, number)}"""
    return {c.name: (i, g.uplink, c.label) for i, m in enumerate(layout(names, driver)) for g in m.groups for c in g.cells}


def match(record, device):
    """{old port: new port}: the same position where possible, else a spare port of the same kind."""
    old, new = places([p["name"] for p in record["ports"]], record["driver"]), places(list(device.ports), device.driver_id)
    usable = {spot: name for name, spot in new.items() if device.ports[name].manageable}
    used, others = in_use(record), [n for n in configured(record) if n not in in_use(record)]
    result = {name: usable[old[name]] for name in used if old[name] in usable}
    planned = {usable.get(old[n]) for n in others}
    for name in used:
        if name in result: continue
        spare = [n for n in sorted(usable.values(), key=lambda n: (n in planned, natural_key(n))) if n not in result.values() and new[n][1] == old[name][1]]
        if spare: result[name] = spare[0]
    for name in others:
        spot = usable.get(old[name])
        if spot and spot not in result.values(): result[name] = spot
    return result


def vlan_name(number, name): return re.sub(r"[^A-Za-z0-9_-]+", "_", name or "").strip("_")[:32] or f"VLAN{number:04d}"


def attempt(driver, device, changes, target, patch):
    """Why the new switch cannot take these settings, or an empty text."""
    try: driver.commands(ChangeSet({target: patch}, dict(changes.vlans)), device)
    except ValueError as error: return str(error)
    return ""


def build(record, device, mapping):
    """(changes, notes). Settings that the new switch does not have are named in the notes, never guessed."""
    if len(set(mapping.values())) != len(mapping): raise ValueError("Two old ports lead to the same new port. Choose another one.")
    changes, notes, driver = ChangeSet(), [], get_driver(device.driver_id)
    members, old = bundled(record), {p["name"]: p for p in record["ports"]}
    wanted = {}
    for name, target in mapping.items():
        port, patch, now = old[name], {}, device.ports[target].config
        if port["vlan"] == "routed": notes.append(f"{short(name)} was a routed port. Set {short(target)} up by hand."); continue
        c = dict(port["config"])
        if c["mode"] not in ("access", "trunk"): c["mode"] = "trunk" if port["vlan"] == "trunk" else "access"
        keys = ["description", "enabled", "poe", "speed", "duplex"]
        if name not in members: keys += [*carried(c), *(("voice_vlan",) if c["mode"] == "access" else ()), "portfast", "bpduguard"]
        for key in keys:
            value = c.get(key)
            if value is None or value == now.get(key): continue
            plain = value in (0, "", "auto", "default", "all")
            if key == "voice_vlan" and not isinstance(value, int) or key not in device.capabilities or offered(device, key, value) is None:
                if not plain: notes.append(f"{short(name)}: {key.replace('_', ' ')} {value} has no equivalent on the new switch.")
                continue
            if key == "portfast" and c["mode"] == "trunk" and value == "enabled": notes.append(f"{short(name)}: PortFast on a trunk is left out."); continue
            patch[key] = offered(device, key, value)
        wanted[target] = patch
    vlans = {int(k): v for k, v in record["vlans"].items()}
    for number, name in sorted(vlans.items()):
        if number != 1 and not 1002 <= number <= 1005 and number not in device.vlans: changes.vlans[number] = vlan_name(number, name)
    if changes.vlans:
        try: driver.commands(ChangeSet(vlans=dict(changes.vlans)), device)
        except ValueError as error: notes.append(f"The VLANs could not be prepared: {error}"); changes.vlans.clear()
    for target, patch in wanted.items():
        if not patch: continue
        refused = attempt(driver, device, changes, target, patch)
        # One setting the port cannot do should not cost it all the others.
        for key in ("poe", "speed", "duplex", "bpduguard", "portfast", "voice_vlan"):
            if refused and key in patch:
                less = {k: v for k, v in patch.items() if k != key}
                if not less or not attempt(driver, device, changes, target, less):
                    notes.append(f"{short(target)}: {key.replace('_', ' ')} {patch[key]} was left out: {refused}"); patch, refused = less, ""
        if refused: notes.append(f"{short(target)} was left out: {refused}")
        elif patch: changes.ports[target] = patch
    for b in record["bundles"]:
        names = [mapping[n] for n in b["ports"] if n in mapping]
        if len(names) < 2: notes.append(f"{b['name']} needs at least two ports on the new switch, so it was left out."); continue
        number = next(n for n in range(1, 4097) if n not in device.bundles and n not in changes.bundles)
        c = b["config"]
        if c.get("mode") not in ("access", "trunk"): notes.append(f"{b['name']} has no clear access or trunk mode, so it was left out."); continue
        patch = {"ports": names, "protocol": "active" if b.get("protocol", "active") not in ("active", "passive", "on") else b.get("protocol", "active"), **{k: v for k, v in carried(c).items() if k in VLAN_KEYS}}
        trial = ChangeSet(dict(changes.ports), dict(changes.vlans), [], changes.bundles | {number: patch})
        try: driver.commands(trial, device); changes.bundles[number] = patch
        except ValueError as error: notes.append(f"{b['name']} was left out: {error}")
    lost = [n for n in in_use(record) if n not in mapping]
    if lost: notes.insert(0, f"{plural(len(lost), 'port')} in use found no place on the new switch: {', '.join(map(short, lost))}.")
    if changes: driver.commands(changes, device)
    return changes, notes


def staying(record):
    """What the old switch had that is not moved, in words."""
    basics_ = record.get("basics")
    if basics_ is None: return "This switch was read by an older version of the app, which did not note what else it was set up for."
    if not basics_["left"]: return ""
    return "The old switch also had " + ", ".join(basics_["left"]) + ". Set those up yourself if you still need them."


def cable_list(record, device, mapping):
    """[(old port, new port, what it leads to)] for the cables that have to move."""
    old = {p["name"]: p for p in record["ports"]}
    leads = lambda p: ", ".join(n for n, _ in p["neighbors"]) or p["config"]["description"]
    return [(short(n), short(mapping[n]) if n in mapping else "no place", leads(old[n])) for n in sorted(in_use(record), key=natural_key)]

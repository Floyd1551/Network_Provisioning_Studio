"""Port settings that most brands have but write their own way: power, speed, edge ports and voice. No GUI dependencies.

A family describes a setting by what each value looks like and the commands that set it:

    portfast = {"default": "disabled", "read": {"enabled": pattern}, "write": {"enabled": [...], "disabled": [...]}}

"where": "global" means the lines are outside the port's own block; the pattern then names its ports in a group.
"link" sets speed and duplex together, for families that have one command for both.
"""
from dataclasses import dataclass, field
import re

NAMES = ("poe", "link", "speed", "duplex", "bpduguard", "portfast", "voice_vlan")
VALUES = {"poe": ("auto", "never"), "speed": ("auto", "10", "100", "1000"), "duplex": ("auto", "full", "half"),
          "portfast": ("default", "enabled", "disabled"), "bpduguard": ("default", "enabled", "disabled"), "voice_vlan": ("none", "set")}


def check(rules, power):
    """Refuse a description that could not work. Returns its patterns."""
    patterns = []
    if ("poe" in rules) != bool(power): raise ValueError("poe needs a table that shows which ports have power")
    if power:
        if set(power) - {"command", "row", "on", "delivering"} or not {"command", "row"} <= set(power): raise ValueError("power needs command and row")
        patterns += [power[key] for key in ("row", "on", "delivering") if key in power]
    if "link" in rules and {"speed", "duplex"} & set(rules): raise ValueError("Use link, or speed and duplex")
    for key, rule in rules.items():
        if key not in NAMES: raise ValueError(f"Unknown setting: {key}")
        if set(rule) - {"default", "where", "read", "write", "speeds"} or "write" not in rule: raise ValueError(f"{key} needs write")
        if set(rule["write"]) - set(("auto", "fixed") if key == "link" else VALUES[key]): raise ValueError(f"{key}: unknown value")
        if key == "link" and (set(rule["write"]) != {"auto", "fixed"} or not rule.get("speeds")): raise ValueError("link needs auto, fixed and speeds")
        if key == "voice_vlan" and set(rule["write"]) != {"none", "set"}: raise ValueError("voice_vlan needs none and set")
        if not all(isinstance(c, str) and c.isascii() and c.isprintable() for lines in rule["write"].values() for c in lines): raise ValueError(f"{key}: commands must be single lines of plain text")
        patterns += rule.get("read", {}).values()
    return patterns


@dataclass
class Settings:
    rules: dict = field(default_factory=dict)
    power: dict | None = None

    @property
    def keys(self): return frozenset(k for key in self.rules for k in (("speed", "duplex") if key == "link" else (key,)))

    @property
    def choices(self):
        """The values this family accepts for each setting that is picked from a list."""
        found = {}
        for key, rule in self.rules.items():
            if key == "link": found |= {"speed": ("auto", *rule["speeds"]), "duplex": VALUES["duplex"]}
            elif key != "voice_vlan": found[key] = tuple(v for v in VALUES[key] if v in rule["write"])
        return found

    def read(self, ports, lines, running, table, full_name, expand, vlans):
        """Fill in each port's settings. table is the power table's text, or empty if the switch has none."""
        by_name = {name: number for number, name in vlans.items()}
        for key, rule in self.rules.items():
            seen = {name: {} for name in ports}
            def note(name, value, match): seen[name][value] = match.groupdict()
            for value, pattern in rule.get("read", {}).items():
                if rule.get("where") == "global":
                    for match in filter(None, (re.fullmatch(pattern, line.strip()) for line in running.splitlines())):
                        for name in expand(match["ports"]):
                            if name in ports: note(name, value, match)
                else:
                    for name in ports:
                        for match in filter(None, (re.fullmatch(pattern, line) for line in lines.get(name, ()))): note(name, value, match)
            if key == "poe": self.read_power(ports, seen, rule, table, full_name); continue
            for name, port in ports.items():
                found = seen[name]
                if key == "link":
                    parts = {k: v for groups in found.values() for k, v in groups.items() if v and k != "ports"}
                    fixed = "fixed" in found or "fixed" not in rule["read"] and bool(parts)
                    port.config.update(speed=parts.get("speed", "auto") if fixed else "auto", duplex=parts.get("duplex", "full").lower() if fixed else "auto")
                elif key == "voice_vlan":
                    value = found["set"]["value"] if "set" in found else 0
                    port.config[key] = by_name.get(value, int(value) if str(value).isdigit() else value)
                else: port.config[key] = next(reversed(list(found)), rule.get("default", "default"))

    def read_power(self, ports, seen, rule, table, full_name):
        rows = {full_name(m["port"]): m for line in table.splitlines() if (m := re.match(self.power["row"], line))}
        for name, port in ports.items():
            if name not in rows: port.config["poe"] = None; continue  # this port cannot supply power
            row = rows[name].groupdict()
            state = "auto" if "on" not in self.power or re.fullmatch(self.power["on"], row["state"]) else "never"
            port.config["poe"] = next(reversed(list(seen[name])), state)
            if "delivering" in self.power: port.poe = "on" if re.fullmatch(self.power["delivering"], row["output"]) else "off"

    def commands(self, name, port, patch, vlans):
        """The commands for one port: those inside its block, and those outside it."""
        inside, outside, config = [], [], port.config
        for key in NAMES:
            if key not in self.rules: continue
            rule, words = self.rules[key], {}
            if key == "link":
                if not {"speed", "duplex"} & set(patch): continue
                speed = patch.get("speed", config["speed"])
                duplex = patch.get("duplex", "auto" if speed == "auto" else config["duplex"])
                if (speed == "auto") != (duplex == "auto"): raise ValueError(f"{name}: this switch sets speed and duplex together. Choose automatic for both, or a fixed speed with full or half duplex.")
                if (speed, duplex) == (config["speed"], config["duplex"]): continue
                step, words = "auto" if speed == "auto" else "fixed", dict(speed=speed, duplex=duplex)
            elif key not in patch: continue
            else:
                value = patch[key]
                if key == "poe" and config["poe"] is None: raise ValueError(f"{name}: the switch does not list this port as able to supply power.")
                if value == config[key]: continue
                if key == "voice_vlan":
                    if value and (config | patch)["mode"] != "access": raise ValueError(f"{name}: a voice VLAN needs access mode. On a trunk, add the phone's VLAN to the allowed VLANs.")
                    step, words = "set" if value else "none", dict(value=value, vlan=vlans.get(value, value))
                else: step = value
            (outside if rule.get("where") == "global" else inside).extend(line.format(port=name, **words) for line in rule["write"][step])
        return inside, outside

"""Device families described as data. One engine runs every library file. No GUI dependencies."""
from dataclasses import dataclass, field, replace
from pathlib import Path
import re
import tomllib
from ..model import Device, Port, natural_key, vlan_set
from . import settings
from .base import CORE, VLAN_FIELDS, Driver, blocks, compact

FOLDER = Path(__file__).parents[1] / "libraries"
KINDS = {"switch", "wireless", "power", "console", "other"}
PROMPTS = {"hash", "angle", "paren", "apc", "cyberpower", "bracket", "shell"}
# Connecting sends these without a review, so a library may only name commands that cannot change a device.
READ_WORDS = {"show", "display", "about", "prodinfo", "olstatus", "phreading", "devreading", "detstatus", "upsabout"}
# Words that can also change a device are permitted only in these exact forms.
READ_EXACT = re.compile(r"cat /etc/version|config -g config(?:\.\w+)+|admin version|system|sys show|ups (?:info|input|output) show|upsbatt show")
PAGING = re.compile(r"terminal (?:length|width) \d+|no page|no paging|screen-length disable|screen-length 0 temporary|config paging disable|skip-page-display|terminal datadump")
PLAIN = re.compile(r"[A-Za-z0-9][\w.:/-]{0,63}")
SPACED = re.compile(r"[A-Za-z0-9][\w .:/-]{0,63}")  # only where the command puts quotes around it


class LibraryError(ValueError): pass


@dataclass
class Table:
    title: str
    command: str
    row: str = ""
    key: str = ""
    detail: str = ""
    state: str = ""
    good: str = ""
    many: bool = False  # several entries on one line
    record: str = ""  # an entry spans lines; group 1 of this pattern says which entry a line starts or belongs to
    fields: dict = field(default_factory=dict)
    more: str = ""  # command that reads one entry's fields when they are needed

    def read(self, text):
        if self.record:
            found, current = {}, None
            for line in text.splitlines():
                if m := re.search(self.record, line): current = found.setdefault(m[1], [])
                if current is not None: current.append(line)
            return [{self.key: ident} | self.values("\n".join(lines)) for ident, lines in found.items()]
        lines = (re.finditer(self.row, line) if self.many else filter(None, [re.match(self.row, line)]) for line in text.splitlines())
        blank = dict.fromkeys(self.fields, "") if self.more else {}
        return [{k: (v or "").strip() for k, v in m.groupdict().items()} | blank for found in lines for m in found]

    def values(self, text): return {name: m[1].strip() if (m := re.search(pattern, text)) else "" for name, pattern in self.fields.items()}


@dataclass
class Action:
    id: str
    label: str
    table: str
    commands: list
    prove: str = ""
    becomes: str = ""
    warning: str = ""
    prompt: str = ""
    accept: str = ""
    choices: list = field(default_factory=list)


@dataclass
class Equipment:
    """A managed device that is not a switch: named facts, and tables of the things it has."""
    hostname: str
    model: str
    version: str
    kind: str
    facts: dict
    tables: dict
    layout: list
    actions: list
    evidence: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    driver_id: str = ""
    platform: str = ""
    persistence: str = ""

    @property
    def running(self): return "\n\n".join(f"> {command}\n{output}" for command, output in self.evidence.items())


@dataclass
class ActionPlan:
    device: Equipment
    action: Action
    rows: list
    value: str
    commands: list


def read_only(command):
    words = command.split()
    if READ_EXACT.fullmatch(command): return True
    return bool(words) and words[0].lower() in READ_WORDS and command.isascii() and command.isprintable() and not set(command) & set("|>;")


def spread(value):
    """'1 10 to 20' as a set of VLAN numbers."""
    text = re.sub(r"\s+to\s+", "-", value.strip())
    text = re.sub(r"-4095$", "-4094", re.sub(r"(?:^|,)4095$", "", text))  # some brands count the reserved VLAN 4095
    if not text: return set()
    return vlan_set(text if text in ("all", "none") else ",".join(text.split()))


def vlan_words(value, chunk=10):
    """A VLAN set as '1 10 to 20' groups short enough for one command each."""
    numbers = vlan_set(value)
    if len(numbers) == 4094: return ["all"]
    if not numbers: return []
    parts = [part.replace("-", " to ") for part in compact(numbers).split(",")]
    return [" ".join(parts[i:i + chunk]) for i in range(0, len(parts), chunk)]


def numbers(version): return tuple(map(int, re.findall(r"\d+", re.match(r"[\d.]*", version)[0])))


def merged(rules, changes):
    return rules | {key: merged(rules.get(key, {}), value) if isinstance(value, dict) else value for key, value in changes.items() if key != "from"}


def for_version(rules, version):
    """The rules with those of the newest listed software version that this device has reached."""
    reached = [entry for entry in rules.get("versions", ()) if numbers(version) >= numbers(entry["from"])]
    return merged(rules, max(reached, key=lambda entry: numbers(entry["from"]))) if reached else rules


def port_list(text):
    """Ports named in a VLAN: '1-5,A1,1/1-1/4' or 'ethe 1/1/1 to 1/1/4 ethe 1/1/9'."""
    text = re.sub(r"\blag \d+(?: to \d+)?", " ", text)
    text = re.sub(r"\s+to\s+", "-", re.sub(r"\beth\w*\s+", " ", text))
    names = []
    for part in re.split(r"[,\s]+", text):
        match = re.fullmatch(r"(\S*?)(\d+)-(\S*?)(\d+)", part)
        if match:
            first, last = int(match[2]), int(match[4])
            if match[1] != match[3] or not 0 <= last - first < 512: raise ValueError(f"Port range not understood: {part}. Discovery stopped.")
            names += [f"{match[1]}{n}" for n in range(first, last + 1)]
        elif part: names.append(part)
    return names


def sections(text):
    """Configuration as (heading, indented lines) pairs."""
    result = []
    for line in text.splitlines():
        if line and not line[0].isspace(): result.append((line, []))
        elif line.strip() and result: result[-1][1].append(line.strip())
    return result


class LibraryDriver(Driver):
    data = {}

    def is_error(self, output): return bool(re.search(self.data["error"], output))
    def matches(self, text): return bool(re.search(self.fingerprint, text))
    def conceal(self, output): return re.sub(self.data["hide"], r"\1(hidden)", output) if "hide" in self.data else output

    def fact(self, pattern, text, default):
        match = re.search(pattern, text) if pattern else None
        return match[1].strip() if match else default


class LibrarySwitch(LibraryDriver):
    """A switch whose VLANs are set on each port, or, with [switch.members], listed under each VLAN."""
    version = ""

    @property
    def rules(self): return for_version(self.data["switch"], self.version)

    @property
    def trunk_edits(self): return self.rules.get("trunk_edits", True)

    @property
    def extras(self): return settings.Settings(self.rules.get("settings", {}), self.rules.get("power"))

    @property
    def capabilities(self): return CORE | self.extras.keys

    @property
    def live(self): return (self.data["switch"]["power"]["command"],) if "power" in self.data["switch"] else ()

    def expand(self, text, known): return port_list(text)

    @property
    def required(self): return tuple(c for c in (self.version_command, self.running_command, self.status_command, self.vlan_command) if c)

    @property
    def optional(self):
        named = [self.data[key]["command"] for key in ("model", "version") if isinstance(self.data.get(key), dict)]
        return tuple(dict.fromkeys(c for c in (*named, *self.live) if c not in self.required))

    def about(self, key, outputs):
        rule = self.data.get(key)
        command, pattern = (rule["command"], rule["pattern"]) if isinstance(rule, dict) else (self.version_command, rule)
        return self.fact(pattern, outputs.get(command, ""), f"Unknown {key}")

    def full_name(self, name):
        match = re.fullmatch(r"([A-Za-z-]+)(\d.*)", name)
        return self.names.get(match[1].lower(), match[1]) + match[2] if match else name

    @property
    def names(self): return {brief.lower(): full for brief, full in self.rules.get("aliases", {}).items()}

    def read_port(self, name, lines):
        rules, port = self.rules["read"], Port(name)
        config, allowed = port.config, vlan_set(self.rules.get("default_allowed", "none"))
        config["mode"] = self.rules.get("default_mode", "access")
        for line in lines:
            def found(key): return re.fullmatch(rules[key], line) if key in rules else None
            if found("disabled"): config["enabled"] = False
            elif found("access"): config["mode"] = "access"
            elif found("trunk"): config["mode"] = "trunk"
            elif m := found("description"): config["description"] = m[1]
            elif m := found("access_vlan"): config["access_vlan"] = int(m[1])
            elif m := found("native_vlan"): config["native_vlan"] = int(m[1])
            elif m := found("only"): allowed = spread(m[1])
            elif m := found("disallow"): allowed -= spread(m[1])
            elif m := found("allow"): allowed |= spread(m[1])
            elif m := found("group"): port.manageable = False; port.metadata["group"] = m[1]
            if any(re.fullmatch(rule, line) for rule in rules["readonly"]): port.manageable = False
        config["allowed_vlans"] = "all" if len(allowed) == 4094 else compact(allowed)
        return port

    def config_vlans(self, parts):
        """Read VLANs and their names from the configuration. Yields (number, name, lines)."""
        flat = [(header, lines) for header, lines in parts] + [(line, []) for header, lines in parts if header == "vlan database" for line in lines]
        for header, lines in flat:
            match = re.fullmatch(self.rules["vlan_config"], header.strip())
            if not match: continue
            name = match.groupdict().get("name") or next((m[1] for line in lines if (m := re.fullmatch(self.rules["vlan_name"], line))), "")
            for number in sorted(spread(match["id"])): yield number, name, lines

    def join_vlans(self, ports, parts, channels):
        """Work out each port's VLANs where the configuration lists ports under VLANs."""
        rules = self.rules["members"]
        untagged, tagged = {}, {name: set() for name in ports}
        for number, _, lines in self.config_vlans(parts):
            for line in lines:
                if m := re.fullmatch(rules["untagged"], line): untagged.update((name, number) for name in port_list(m[1]))
                elif m := re.fullmatch(rules["tagged"], line):
                    for name in port_list(m[1]): tagged.setdefault(name, set()).add(number)
        for group, members in channels.items():  # a link group is listed by its own name; its ports share its VLANs
            for listed in {n for n in (*untagged, *tagged) if n.lower() == group}:
                for name in members:
                    if listed in untagged: untagged[name] = untagged[listed]
                    tagged[name] = tagged[name] | tagged.get(listed, set())
        for name, port in ports.items():
            native, others = untagged.get(name), tagged[name]
            if native is None and not others and "default_vlan" in rules: native = rules["default_vlan"]
            if native is None and not others or name in untagged and native in others: port.manageable = False
            port.config.update(mode="trunk" if others else "access", access_vlan=native, native_vlan=native, allowed_vlans=compact(others))

    def groups(self, ports, parts):
        """Link groups by name. Their members are read-only, because the group owns their settings."""
        found = {}
        for name, port in ports.items():
            if "group" in port.metadata: found.setdefault(self.rules.get("group_name", "{}").format(port.metadata["group"]).lower(), []).append(name)
        for header, lines in parts:
            match = next((m for rule in self.rules.get("groups", ()) if (m := re.fullmatch(rule, header.strip()))), None)
            if not match: continue
            named = match.groupdict()
            texts = [named["ports"]] if named.get("ports") else [m[1] for line in lines if (m := re.fullmatch(self.rules["group_ports"], line))]
            members = [name for text in texts for name in port_list(text) if name in ports]
            for name in members: ports[name].manageable = False
            if named.get("group"): found[self.rules.get("group_name", "{}").format(named["group"]).lower()] = members
        return found

    def parse(self, outputs):
        self.version = self.about("version", outputs)
        rules, running = self.rules, outputs[self.running_command]
        found = {}
        for name, lines in blocks(running).items():
            match = re.fullmatch(rules.get("interface", "(.+)"), name)
            if match: found.setdefault(self.full_name(match[1]), []).extend(lines)
        rows = [m for line in outputs[self.status_command].splitlines() if (m := re.match(rules["status_row"], line))]
        if rules.get("unlisted"):  # this family leaves ports with default settings out of its configuration
            for row in rows: found.setdefault(self.full_name(row["port"]), [])
        ports = {name: self.read_port(name, lines) for name, lines in found.items() if re.fullmatch(self.interface_pattern, name)}
        parts = sections(running)
        channels = self.groups(ports, parts)
        if "members" in rules: self.join_vlans(ports, parts, channels)
        for row in rows:
            port = ports.get(self.full_name(row["port"]))
            if not port: continue
            port.status, port.speed = rules["states"].get(row["status"], rules.get("other_state", "unknown")), row.groupdict().get("speed") or "unknown"
            if port.status == "notconnect" and not port.config["enabled"]: port.status = "disabled"
        if not self.trunk_edits:
            for port in ports.values():
                if port.config["mode"] != "trunk": continue
                port.manageable = False
                if "members" not in rules: port.config["allowed_vlans"] = "not read"
        if self.vlan_command: vlans = {int(m["id"]): m["name"] for line in outputs[self.vlan_command].splitlines() if (m := re.match(rules["vlan_row"], line))}
        else:
            vlans = {1: ""}
            for number, name, _ in self.config_vlans(parts): vlans[number] = name or vlans.get(number, "")
            vlans = {number: name or f"VLAN {number}" for number, name in sorted(vlans.items())}
        host, model = self.fact(rules["hostname"], running, ""), self.about("model", outputs)
        if not host and not rules.get("hostname_optional"): raise ValueError("Missing hostname in configuration; refusing incomplete discovery.")
        device = self.finish_device(outputs, ports, vlans, host or model, model, self.version, lines=found)
        device.aliases = {brief: full.lower() for brief, full in self.names.items()}
        device.links = {"channels": channels, "address_row": rules.get("address_row", ""), "ruled": rules.get("neighbor_table") == "ruled"}
        if not self.trunk_edits: device.warnings.append(f"{self.label}: trunk ports are shown but cannot be edited yet.")
        return device

    def commands(self, changes, device):
        self.validate(changes, device)
        self.version = device.version
        write, result = self.rules["write"], []
        def add(step, **values): result.extend(line.format(**values) for line in write.get(step, ()))
        add("begin")
        for number, name in sorted(changes.vlans.items()): add("vlan", id=number, name=name)
        for name, patch in changes.ports.items():
            port, joining = device.ports[name], "members" in self.rules
            intent = self.intent(patch, port, device, changes) if set(patch) & VLAN_FIELDS else None
            inside, outside = self.extras.commands(name, port, patch, device.vlans | changes.vlans)
            if intent and intent[0]["mode"] == "trunk" and not self.trunk_edits:
                raise ValueError(f"{self.label}: trunk ports cannot be edited yet, because the commands differ between software versions. Use Raw console.")
            start = len(result)
            if patch.get("enabled") is False: add("disable")
            if "description" in patch: add("description" if patch["description"] else "no_description", value=patch["description"])
            if intent and not joining:
                if "mode" in patch:
                    if patch["mode"] != port.config["mode"]: add("leave_" + port.config["mode"].split()[-1])
                    add(patch["mode"])
                for key in ("access_vlan", "native_vlan"):
                    if key in patch: add(key, value=patch[key])
                if "allowed_vlans" in patch and "allow_add" in write:
                    had, wanted = vlan_set(port.config["allowed_vlans"]), vlan_set(patch["allowed_vlans"])
                    if self.rules.get("tagged_only"):
                        if intent[1] in wanted: raise ValueError("Allowed VLANs list tagged VLANs only here; leave out the native VLAN.")
                        if wanted - (device.vlans.keys() | changes.vlans.keys()): raise ValueError("Create every tagged VLAN before assigning it, and list them; all cannot be used here.")
                    if had - wanted: add("allow_remove", value=compact(had - wanted))
                    if wanted - had: add("allow_add", value=compact(wanted - had))
                elif "allowed_vlans" in patch:
                    add("clear_allowed")
                    for words in vlan_words(patch["allowed_vlans"]): add("allowed_vlans", value=words)
            result += inside
            if patch.get("enabled") is True and not (intent and joining): add("enable")
            self.inside(result, start, "port", port=name)
            result += outside
            if not (intent and joining): continue
            self.join_commands(name, port, intent, device, changes, result)
            if patch.get("enabled") is True:
                start = len(result); add("enable"); self.inside(result, start, "port", port=name)
        add("end")
        return result

    def intent(self, patch, port, device, changes):
        """A trunk whose untagged VLAN the switch does not list keeps it, unless the change names one."""
        listed = port.config["native_vlan"] is not None
        if listed or port.config["mode"] != "trunk" or {"mode", "native_vlan"} & set(patch) - {k for k in patch if patch[k] == port.config[k]}: return self.vlan_intent(patch, port, device, changes)
        return port.config | patch, None, vlan_set((port.config | patch)["allowed_vlans"])

    def inside(self, result, start, step, **values):
        """Wrap the commands added since start in the context they belong to."""
        body = result[start:]
        if not body: return
        write = self.rules["write"]
        result[start:] = [line.format(**values) for line in write[step]] + body + write["leave_" + step]

    def join_commands(self, name, port, intent, device, changes, result):
        desired, native, tagged = intent
        write, config = self.rules["write"], port.config
        if desired["mode"] == "trunk" and desired["allowed_vlans"] in ("all", "none"): raise ValueError("List the tagged VLANs for this trunk; all and none cannot be used here.")
        if native in tagged: raise ValueError("Allowed VLANs list tagged VLANs only here; leave out the native VLAN.")
        if tagged - (device.vlans.keys() | changes.vlans.keys()): raise ValueError("Create every tagged VLAN before assigning it.")
        old, had = config["native_vlan"], vlan_set(config["allowed_vlans"])
        base = self.rules["members"].get("default_vlan")
        if desired["mode"] == "trunk" and native == base and base is not None: raise ValueError(f"This switch does not list VLAN {base} as a trunk's untagged VLAN, so the change could not be checked. Choose another native VLAN.")
        steps = []
        # Some families must return a port to the default VLAN before it can join another.
        strict = "untag_out" in write
        if strict and old not in (native, base, None): steps.append(("untag_out", old))
        if strict and native in had: steps.append(("tag_out", native))
        if native not in (old, base, None): steps.append(("untag", native))
        steps += [("tag", number) for number in sorted(tagged - had)] + [("tag_out", number) for number in sorted(had - tagged - {native})]
        for step, number in steps:
            start = len(result); result.extend(line.format(port=name) for line in write[step]); self.inside(result, start, "member", id=number)

    def recover(self, service):
        for command in self.rules["write"]["end"]: service.execute(command)


class LibraryEquipment(LibraryDriver):
    @property
    def required(self): return (self.version_command,)

    @property
    def optional(self):
        commands = [item["command"] for item in self.data["facts"]] + [table.command for table in self.data["tables"]]
        commands += [self.data[key]["command"] for key in ("hostname", "model", "version") if isinstance(self.data.get(key), dict)]
        return tuple(dict.fromkeys(c for c in commands if c != self.version_command))

    def normalize_config(self, text): return ""  # readings change constantly; there is no configuration text to compare

    def parse(self, outputs):
        identity = outputs[self.version_command]
        if not self.matches(identity): raise ValueError(f"Device identity does not match {self.label}.")
        usable = {command: text for command, text in outputs.items() if not self.is_error(text)}
        tables = {table.title: table.read(usable.get(table.command, "")) for table in self.data["tables"]}
        if not any(tables.values()): raise ValueError(f"{self.label}: nothing in the device's answers was recognized. Discovery stopped.")
        def about(key, default):
            rule = self.data.get(key)
            command, pattern = (rule["command"], rule["pattern"]) if isinstance(rule, dict) else (self.version_command, rule)
            return self.fact(pattern, usable.get(command, ""), default) or default
        facts = {item["name"]: self.fact(item["pattern"], usable.get(item["command"], ""), "") for item in self.data["facts"]}
        warnings = [f"Not available on this device: {command}" for command in outputs if command not in usable]
        warnings += [f"{table.title}: no entries recognized" for table in self.data["tables"] if table.command in usable and not tables[table.title]]
        warnings.append(f"{self.label}: experimental; not hardware-qualified.")
        return Equipment(about("hostname", self.label), about("model", "Unknown model"), about("version", "Unknown version"), self.data["kind"], {k: v for k, v in facts.items() if v}, tables,
                         self.data["tables"], self.data["actions"], outputs, warnings, self.id, self.label, self.persistence)

    def plan(self, device, action_id, keys, value=""):
        """Work out the exact commands for an action, refusing anything that is not a plain value."""
        if device.driver_id != self.id: raise ValueError("Device/library mismatch; reconnect.")
        action = next(a for a in device.actions if a.id == action_id)
        if action.table:
            key = next(t.key for t in device.layout if t.title == action.table)
            rows = [row for row in device.tables[action.table] if row[key] in keys]
            if not rows or len(rows) != len(set(keys)): raise ValueError("Select items that are still listed on the device.")
        else:  # applies to the device itself, and is proven by one of its facts if the device reports it
            rows = [{}]
            if action.prove not in device.facts: action = replace(action, prove="")
        if action.prompt:
            if len(rows) != 1: raise ValueError("Select one item for this change.")
            if value not in action.choices if action.choices else not re.fullmatch(action.accept, value): raise ValueError("That value is not allowed: " + action.prompt)
        commands = []
        for row in rows:
            for template in action.commands:
                used = {name: value if name == "value" else row[name] for name in re.findall(r"\{(\w+)\}", template)}
                if not all((SPACED if name == "value" and '"{value}"' in template else PLAIN).fullmatch(text) for name, text in used.items()): raise ValueError("The device reported a name that cannot be used safely in a command. Use Raw console for this item.")
                commands.append(template.format(**used))
        return ActionPlan(device, action, rows, value, commands)

    def detail_commands(self, device, title, keys):
        """The read command for each selected entry of a table whose settings are read on request."""
        table = next(t for t in device.layout if t.title == title)
        result = {}
        for row in device.tables[title] if table.more else ():
            if row[table.key] not in keys: continue
            used = {name: row[name] for name in re.findall(r"\{(\w+)\}", table.more)}
            if not all(PLAIN.fullmatch(text) for text in used.values()): raise ValueError("The device reported a name that cannot be used safely in a command.")
            result[row[table.key]] = table.more.format(**used)
        return result

    def check(self, plan, after):
        """Describe what did not take effect. Empty when proven, or when the action has no provable state."""
        action = plan.action
        if not action.prove: return []
        wanted = action.becomes.replace("{value}", plan.value)
        if not action.table:
            now = after.facts.get(action.prove, "nothing")
            return [] if now == wanted else [f"expected {action.prove} {wanted}, read {now}"]
        key = next(t.key for t in after.layout if t.title == action.table)
        problems = []
        for row in plan.rows:
            ident = wanted if action.prove == key else row[key]
            now = next((r for r in after.tables[action.table] if r[key] == ident), None)
            if now is None or now[action.prove] != wanted: problems.append(f"{row[key]}: expected {action.prove} {wanted}, read {now[action.prove] if now else 'nothing'}")
        return problems


def need(data, keys, where):
    missing = [key for key in keys if key not in data]
    if missing: raise LibraryError(f"{where} is missing {', '.join(missing)}")


def check_switch(rules):
    """Check one set of switch rules. Returns its patterns."""
    joining = "members" in rules
    need(rules, ("running", "status", "hostname", "ports", "status_row", "states", "read", "write"), "[switch]")
    need(rules, ("vlan_row",) if "vlans" in rules else ("vlan_config", "vlan_name"), "[switch]")
    need(rules["read"], ("description", "disabled", "readonly") + (() if joining else ("trunk", "access_vlan", "native_vlan", "allow", "disallow")), "[switch.read]")
    steps = ("begin", "end", "vlan", "port", "leave_port", "description", "no_description", "enable", "disable")
    if joining: need(rules, ("vlan_config",), "[switch]"); need(rules["members"], ("untagged", "tagged"), "[switch.members]"); steps += ("member", "leave_member", "untag")
    else: steps += ("access", "access_vlan")
    if rules.get("trunk_edits", True): steps += ("tag", "tag_out") if joining else ("trunk", "native_vlan") + (("allow_add", "allow_remove") if "allow_add" in rules["write"] else ("clear_allowed", "allowed_vlans"))
    need(rules["write"], steps, "[switch.write]")
    if not all(isinstance(c, str) and c.isascii() and c.isprintable() for lines in rules["write"].values() for c in lines): raise LibraryError("[switch.write] commands must be single lines of plain text")
    patterns = [rules[k] for k in ("hostname", "ports", "status_row", "vlan_row", "vlan_config", "vlan_name", "interface", "address_row", "group_ports") if k in rules]
    patterns += rules.get("groups", []) + [rules["members"][k] for k in ("untagged", "tagged") if joining] + [p for v in rules["read"].values() for p in (v if isinstance(v, list) else [v])]
    try: patterns += settings.check(rules.get("settings", {}), rules.get("power"))
    except ValueError as error: raise LibraryError(f"[switch.settings] {error}") from None
    return patterns


def build(data):
    """Check a library's contents and return its driver class."""
    need(data, ("id", "label", "kind", "prompt", "identify", "fingerprint", "error"), "The library")
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,39}", data["id"]): raise LibraryError("id needs 3–40 lowercase letters, numbers or underscores")
    if data["kind"] not in KINDS: raise LibraryError("Unknown kind: " + data["kind"])
    if data["prompt"] not in PROMPTS: raise LibraryError("Unknown prompt style: " + data["prompt"])
    data = data | {"facts": data.get("facts", []), "setup": data.get("setup", [])}
    attributes = dict(data=data, id=data["id"], label=data["label"], prompt=data["prompt"], version_command=data["identify"], fingerprint=data["fingerprint"],
                      setup=tuple(data["setup"]), ssh=data.get("ssh", ""), kind=data["kind"], persistence=data.get("persistence", Driver.persistence))
    reads = [data["identify"]]
    if data["kind"] == "switch":
        need(data, ("switch",), "The library")
        rules = data["switch"]
        patterns = check_switch(rules)
        for entry in rules.get("versions", ()):
            need(entry, ("from",), "[[switch.versions]]")
            if not numbers(entry["from"]) or {"power", "running", "status", "vlans"} & set(entry): raise LibraryError("[[switch.versions]] needs a version number, and cannot change what is read")
            patterns += check_switch(merged(rules, entry))
        neighbors, addresses = tuple(rules.get("neighbors", ())), tuple(rules.get("addresses", ()))
        if "power" in rules: reads.append(rules["power"]["command"])
        reads += [rules["running"], rules["status"], *([rules["vlans"]] if "vlans" in rules else []), *neighbors, *addresses]
        for key in ("model", "version"):
            if isinstance(data.get(key), dict): reads.append(data[key]["command"]); patterns.append(data[key]["pattern"])
        if rule := rules.get("save"):
            if set(rule) - {"command", "question", "confirmed", "check", "same"} or not {"confirmed", "check"} & set(rule): raise LibraryError("[switch.save] needs a command, and confirmed or check to prove it worked")
            need(rule, ("command",), "[switch.save]")
            if not (rule["command"].isascii() and rule["command"].isprintable()): raise LibraryError("[switch.save] command must be a single line of plain text")
            if "check" in rule: reads.append(rule["check"])
            patterns += [rule[key] for key in ("question", "confirmed", "same") if key in rule]
            attributes |= {"save_" + key: value for key, value in rule.items()}
        base = LibrarySwitch
        attributes |= dict(running_command=rules["running"], status_command=rules["status"], vlan_command=rules.get("vlans", ""), neighbor_commands=neighbors,
                           address_commands=addresses, interface_pattern=rules["ports"])
    else:
        need(data, ("tables",), "The library")
        try:
            data["tables"] = [Table(**table) for table in data["tables"]]
            data["actions"] = [Action(**action) for action in data.get("actions", [])]
        except TypeError as error: raise LibraryError(str(error)) from None
        for table in data["tables"]:
            if not table.key or bool(table.row) == bool(table.record): raise LibraryError(f"{table.title}: needs key, and either row or record")
            if bool(table.fields) != bool(table.record or table.more): raise LibraryError(f"{table.title}: fields go with record or more")
        patterns = [p for t in data["tables"] for p in (t.row, t.record, *t.fields.values())] + [f["pattern"] for f in data["facts"]] + [a.accept for a in data["actions"]]
        reads += [t.command for t in data["tables"]] + [f["command"] for f in data["facts"]] + [re.sub(r"\{\w+\}", "1", t.more) for t in data["tables"] if t.more]
        for key in ("hostname", "model", "version"):
            if isinstance(data.get(key), dict): reads.append(data[key]["command"]); patterns.append(data[key]["pattern"])
        base = LibraryEquipment
    patterns += [data["fingerprint"], data["error"], *([data["hide"]] if "hide" in data else [])] + [data[k] for k in ("hostname", "version", "model") if isinstance(data.get(k), str)]
    try:
        for pattern in patterns: re.compile(pattern)
    except re.error as error: raise LibraryError(f"Invalid pattern: {error}") from None
    if "hide" in data and re.compile(data["hide"]).groups != 1: raise LibraryError("hide needs one group, holding the part to keep")
    for command in reads:
        if not read_only(command): raise LibraryError(f"Not a permitted read command: {command}")
    for command in data["setup"]:
        if not PAGING.fullmatch(command): raise LibraryError(f"Setup may only turn paging off: {command}")
    if base is LibraryEquipment:
        columns = {t.title: set(re.compile(t.row).groupindex) | set(t.fields) | ({t.key} if t.record else set()) for t in data["tables"]}
        columns[""] = {f["name"] for f in data["facts"]}
        for table in data["tables"]:
            if set(re.findall(r"\{(\w+)\}", table.more)) - set(re.compile(table.row).groupindex): raise LibraryError(f"{table.title}: more uses a value its row does not have")
            if {c for c in (table.key, table.detail, table.state) if c} - columns[table.title]: raise LibraryError(f"{table.title}: key, detail and state must be named in its row pattern")
        for action in data["actions"]:
            if action.table not in columns: raise LibraryError(f"{action.label}: unknown table {action.table}")
            used = {name for command in action.commands for name in re.findall(r"\{(\w+)\}", command)} | ({action.prove} - {""})
            if not action.table and used - {"value", action.prove}: raise LibraryError(f"{action.label}: has no table to take values from")
            if used - columns[action.table] - ({"value"} if action.prompt else set()): raise LibraryError(f"{action.label}: uses a value its table does not have")
            if not all(c.isascii() and c.isprintable() for c in action.commands): raise LibraryError(f"{action.label}: commands must be single lines of plain text")
    return type("Library_" + data["id"], (base,), attributes)


def load(path):
    try: return build(tomllib.loads(Path(path).read_text(encoding="utf-8-sig")))
    except LibraryError as error: raise LibraryError(f"{Path(path).name}: {error}") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error: raise LibraryError(f"{Path(path).name}: {error}") from None


def built_in(): return [load(path) for path in sorted(FOLDER.glob("*.toml"))]

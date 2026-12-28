"""Device families described as data. One engine runs every library file. No GUI dependencies."""
from dataclasses import dataclass, field
from pathlib import Path
import re
import tomllib
from ..model import Device, Port, natural_key, vlan_set
from .base import CORE, VLAN_FIELDS, Driver, blocks, compact

FOLDER = Path(__file__).parents[1] / "libraries"
KINDS = {"switch", "wireless", "power", "console", "other"}
PROMPTS = {"hash", "angle", "paren", "apc"}
# Connecting sends these without a review, so a library may only name commands that cannot change a device.
READ_WORDS = {"show", "display", "about", "prodinfo", "olstatus", "phreading", "devreading"}
PAGING = re.compile(r"terminal (?:length|width) \d+|no page|no paging|screen-length disable|screen-length 0 temporary|config paging disable|skip-page-display")
PLAIN = re.compile(r"[A-Za-z0-9][\w.:/-]{0,63}")


class LibraryError(ValueError): pass


@dataclass
class Table:
    title: str
    command: str
    row: str
    key: str
    detail: str = ""
    state: str = ""
    good: str = ""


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
    return bool(words) and words[0].lower() in READ_WORDS and command.isascii() and command.isprintable() and not set(command) & set("|>;")


def spread(value):
    """'1 10 to 20' as a set of VLAN numbers."""
    text = re.sub(r"\s+to\s+", "-", value.strip())
    return vlan_set(text if text in ("all", "none") else ",".join(text.split()))


def vlan_words(value, chunk=10):
    """A VLAN set as '1 10 to 20' groups short enough for one command each."""
    numbers = vlan_set(value)
    if len(numbers) == 4094: return ["all"]
    if not numbers: return []
    parts = [part.replace("-", " to ") for part in compact(numbers).split(",")]
    return [" ".join(parts[i:i + chunk]) for i in range(0, len(parts), chunk)]


class LibraryDriver(Driver):
    data = {}

    def is_error(self, output): return bool(re.search(self.data["error"], output))
    def matches(self, text): return bool(re.search(self.fingerprint, text))

    def fact(self, pattern, text, default):
        match = re.search(pattern, text) if pattern else None
        return match[1].strip() if match else default


class LibrarySwitch(LibraryDriver):
    capabilities = CORE

    def full_name(self, name):
        match = re.fullmatch(r"([A-Za-z-]+)(\d.*)", name)
        return self.data["switch"]["aliases"].get(match[1], match[1]) + match[2] if match else name

    def read_port(self, name, lines):
        rules, port = self.data["switch"]["read"], Port(name)
        config, allowed = port.config, vlan_set(self.data["switch"]["default_allowed"])
        config["mode"] = "access"
        for line in lines:
            def found(key): return re.fullmatch(rules[key], line)
            if found("disabled"): config["enabled"] = False
            elif found("trunk"): config["mode"] = "trunk"
            elif m := found("description"): config["description"] = m[1]
            elif m := found("access_vlan"): config["access_vlan"] = int(m[1])
            elif m := found("native_vlan"): config["native_vlan"] = int(m[1])
            elif m := found("disallow"): allowed -= spread(m[1])
            elif m := found("allow"): allowed |= spread(m[1])
            if any(re.fullmatch(rule, line) for rule in rules["readonly"]): port.manageable = False
        config["allowed_vlans"] = "all" if len(allowed) == 4094 else compact(allowed)
        return port

    def parse(self, outputs):
        rules, running = self.data["switch"], outputs[self.running_command]
        ports = {name: self.read_port(name, lines) for name, lines in blocks(running).items() if re.fullmatch(self.interface_pattern, name)}
        for line in outputs[self.status_command].splitlines():
            match = re.match(rules["status_row"], line)
            port = ports.get(self.full_name(match["port"])) if match else None
            if port: port.status, port.speed = rules["states"].get(match["status"], "unknown"), match["speed"]
        rows = (re.match(rules["vlan_row"], line) for line in outputs[self.vlan_command].splitlines())
        host = self.fact(rules["hostname"], running, "")
        if not host: raise ValueError("Missing hostname in configuration; refusing incomplete discovery.")
        identity = outputs[self.version_command]
        device = self.finish_device(outputs, ports, {int(m["id"]): m["name"] for m in rows if m}, host,
                                    self.fact(self.data.get("model"), identity, "Unknown model"), self.fact(self.data.get("version"), identity, "Unknown version"))
        device.aliases = {brief.lower(): full.lower() for brief, full in rules["aliases"].items()}
        return device

    def commands(self, changes, device):
        self.validate(changes, device)
        write, result = self.data["switch"]["write"], []
        def add(step, **values): result.extend(line.format(**values) for line in write[step])
        add("begin")
        for number, name in sorted(changes.vlans.items()): add("vlan", id=number, name=name)
        for name, patch in changes.ports.items():
            if set(patch) & VLAN_FIELDS: self.vlan_intent(patch, device.ports[name], device, changes)
            add("port", port=name)
            if patch.get("enabled") is False: add("disable")
            if "description" in patch: add("description" if patch["description"] else "no_description", value=patch["description"])
            if "mode" in patch: add(patch["mode"])
            for key in ("access_vlan", "native_vlan"):
                if key in patch: add(key, value=patch[key])
            if "allowed_vlans" in patch:
                add("clear_allowed")
                for words in vlan_words(patch["allowed_vlans"]): add("allowed_vlans", value=words)
            if patch.get("enabled") is True: add("enable")
            add("leave_port")
        add("end")
        return result

    def recover(self, service):
        for command in self.data["switch"]["write"]["end"]: service.execute(command)


class LibraryEquipment(LibraryDriver):
    @property
    def required(self): return (self.version_command,)

    @property
    def optional(self):
        commands = [item["command"] for item in self.data["facts"]] + [table.command for table in self.data["tables"]]
        if isinstance(self.data.get("model"), dict): commands.append(self.data["model"]["command"])
        return tuple(dict.fromkeys(c for c in commands if c != self.version_command))

    def normalize_config(self, text): return ""  # readings change constantly; there is no configuration text to compare

    def parse(self, outputs):
        identity = outputs[self.version_command]
        if not self.matches(identity): raise ValueError(f"Device identity does not match {self.label}.")
        usable = {command: text for command, text in outputs.items() if not self.is_error(text)}
        tables = {}
        for table in self.data["tables"]:
            rows = (re.match(table.row, line) for line in usable.get(table.command, "").splitlines())
            tables[table.title] = [{k: (v or "").strip() for k, v in m.groupdict().items()} for m in rows if m]
        if not any(tables.values()): raise ValueError(f"{self.label}: nothing in the device's answers was recognized. Discovery stopped.")
        model = self.data.get("model") or {}
        facts = {item["name"]: self.fact(item["pattern"], usable.get(item["command"], ""), "") for item in self.data["facts"]}
        warnings = [f"Not available on this device: {command}" for command in outputs if command not in usable]
        warnings += [f"{table.title}: no entries recognized" for table in self.data["tables"] if table.command in usable and not tables[table.title]]
        warnings.append(f"{self.label}: experimental; not hardware-qualified.")
        return Equipment(self.fact(self.data.get("hostname"), identity, self.label), self.fact(model.get("pattern"), usable.get(model.get("command"), ""), "Unknown model"),
                         self.fact(self.data.get("version"), identity, "Unknown version"), self.data["kind"], {k: v for k, v in facts.items() if v}, tables,
                         self.data["tables"], self.data["actions"], outputs, warnings, self.id, self.label, self.persistence)

    def plan(self, device, action_id, keys, value=""):
        """Work out the exact commands for an action, refusing anything that is not a plain value."""
        if device.driver_id != self.id: raise ValueError("Device/library mismatch; reconnect.")
        action = next(a for a in device.actions if a.id == action_id)
        key = next(t.key for t in device.layout if t.title == action.table)
        rows = [row for row in device.tables[action.table] if row[key] in keys]
        if not rows or len(rows) != len(set(keys)): raise ValueError("Select items that are still listed on the device.")
        if action.prompt:
            if len(rows) != 1: raise ValueError("Select one item for this change.")
            if not re.fullmatch(action.accept, value): raise ValueError("That value is not allowed: " + action.prompt)
        commands = []
        for row in rows:
            for template in action.commands:
                used = {name: value if name == "value" else row[name] for name in re.findall(r"\{(\w+)\}", template)}
                if not all(PLAIN.fullmatch(text) for text in used.values()): raise ValueError("The device reported a name that cannot be used safely in a command. Use Raw console for this item.")
                commands.append(template.format(**used))
        return ActionPlan(device, action, rows, value, commands)

    def check(self, plan, after):
        """Describe what did not take effect. Empty when proven, or when the action has no provable state."""
        action = plan.action
        if not action.prove: return []
        key = next(t.key for t in after.layout if t.title == action.table)
        wanted = action.becomes.replace("{value}", plan.value)
        problems = []
        for row in plan.rows:
            ident = wanted if action.prove == key else row[key]
            now = next((r for r in after.tables[action.table] if r[key] == ident), None)
            if now is None or now[action.prove] != wanted: problems.append(f"{row[key]}: expected {action.prove} {wanted}, read {now[action.prove] if now else 'nothing'}")
        return problems


def need(data, keys, where):
    missing = [key for key in keys if key not in data]
    if missing: raise LibraryError(f"{where} is missing {', '.join(missing)}")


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
        need(rules, ("running", "status", "vlans", "hostname", "ports", "status_row", "vlan_row", "states", "aliases", "default_allowed", "read", "write"), "[switch]")
        need(rules["read"], ("description", "disabled", "trunk", "access_vlan", "native_vlan", "allow", "disallow", "readonly"), "[switch.read]")
        need(rules["write"], ("begin", "end", "vlan", "port", "leave_port", "description", "no_description", "enable", "disable", "access", "trunk",
                              "access_vlan", "native_vlan", "clear_allowed", "allowed_vlans"), "[switch.write]")
        patterns = [rules[k] for k in ("hostname", "ports", "status_row", "vlan_row")] + [p for v in rules["read"].values() for p in (v if isinstance(v, list) else [v])]
        neighbors, addresses = tuple(rules.get("neighbors", ())), tuple(rules.get("addresses", ()))
        reads += [rules["running"], rules["status"], rules["vlans"], *neighbors, *addresses]
        base = LibrarySwitch
        attributes |= dict(running_command=rules["running"], status_command=rules["status"], vlan_command=rules["vlans"], neighbor_commands=neighbors,
                           address_commands=addresses, interface_pattern=rules["ports"])
    else:
        need(data, ("tables",), "The library")
        try:
            data["tables"] = [Table(**table) for table in data["tables"]]
            data["actions"] = [Action(**action) for action in data.get("actions", [])]
        except TypeError as error: raise LibraryError(str(error)) from None
        patterns = [t.row for t in data["tables"]] + [f["pattern"] for f in data["facts"]] + [a.accept for a in data["actions"]]
        reads += [t.command for t in data["tables"]] + [f["command"] for f in data["facts"]]
        if isinstance(data.get("model"), dict): reads.append(data["model"]["command"]); patterns.append(data["model"]["pattern"])
        base = LibraryEquipment
    patterns += [data["fingerprint"], data["error"]] + [data[k] for k in ("hostname", "version", "model") if isinstance(data.get(k), str)]
    try: compiled = [re.compile(p) for p in patterns]
    except re.error as error: raise LibraryError(f"Invalid pattern: {error}") from None
    for command in reads:
        if not read_only(command): raise LibraryError(f"Not a permitted read command: {command}")
    for command in data["setup"]:
        if not PAGING.fullmatch(command): raise LibraryError(f"Setup may only turn paging off: {command}")
    if base is LibraryEquipment:
        columns = {t.title: set(pattern.groupindex) for t, pattern in zip(data["tables"], compiled)}
        for table in data["tables"]:
            if {c for c in (table.key, table.detail, table.state) if c} - columns[table.title]: raise LibraryError(f"{table.title}: key, detail and state must be named in its row pattern")
        for action in data["actions"]:
            if action.table not in columns: raise LibraryError(f"{action.label}: unknown table {action.table}")
            used = {name for command in action.commands for name in re.findall(r"\{(\w+)\}", command)} | ({action.prove} - {""})
            if used - columns[action.table] - ({"value"} if action.prompt else set()): raise LibraryError(f"{action.label}: uses a value its table does not have")
            if not all(c.isascii() and c.isprintable() for c in action.commands): raise LibraryError(f"{action.label}: commands must be single lines of plain text")
    return type("Library_" + data["id"], (base,), attributes)


def load(path):
    try: return build(tomllib.loads(Path(path).read_text(encoding="utf-8-sig")))
    except LibraryError as error: raise LibraryError(f"{Path(path).name}: {error}") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error: raise LibraryError(f"{Path(path).name}: {error}") from None


def built_in(): return [load(path) for path in sorted(FOLDER.glob("*.toml"))]

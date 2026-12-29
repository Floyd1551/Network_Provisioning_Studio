"""Platform driver contract and shared, conservative parsing utilities."""
import re
from .. import driver as ios, port_errors
from ..bundles import touched
from ..model import Device, Port, natural_key, safe_text, vlan_set
from .settings import Settings

CORE = frozenset({"description", "enabled", "mode", "access_vlan", "native_vlan", "allowed_vlans"})
VLAN_FIELDS = {"mode", "access_vlan", "native_vlan", "allowed_vlans"}


def compact(numbers):
    values = sorted(set(numbers))
    ranges = []
    while values:
        first = last = values.pop(0)
        while values and values[0] == last + 1: last = values.pop(0)
        ranges.append(str(first) if first == last else f"{first}-{last}")
    return ",".join(ranges) or "none"


def quoted(value):
    safe_text(value)
    if any(char in value for char in '\\"'):
        raise ValueError('Quoted vendor descriptions cannot contain a double quote or backslash.')
    return '"' + value + '"'


def blocks(text):
    """Configuration stanzas keyed by their full interface identifier."""
    result, current = {}, None
    for line in text.splitlines():
        if line.startswith("interface "):
            current = line[10:].strip()
            result[current] = []
        elif line and not line[0].isspace(): current = None
        elif current and line.strip(): result[current].append(line.strip())
    return result


def standard_vlans(text):
    result = {}
    current = None
    for line in text.splitlines():
        match = re.match(r"^\s*\*?\s*(\d+)\s+(\S+)\s+(?:active|up|down|suspend|act/unsup|port-based)\b", line, re.I)
        if match: result[int(match[1])] = match[2]
        match = re.match(r"^\s*VLAN\s*(?:ID)?\s*:?\s*(\d+)\s*$", line, re.I)
        if match: current = int(match[1])
        match = re.match(r"^\s*(?:VLAN )?Name\s*:\s*(\S+)", line, re.I)
        if match and current is not None: result[current] = match[1]
    return result


class Driver:
    id = ""
    label = ""
    fingerprint = r"(?!)"
    version_command = "show version"
    running_command = "show running-config"
    setup = ("terminal length 0",)
    optional = ()
    live = ()  # optional commands whose answers change with the ports
    neighbor_commands = ()
    address_commands = ()  # alternatives; the first one the device accepts is used
    capabilities = CORE
    interface_pattern = r"(?!)"
    persistence = "Changes take effect now. A reboot undoes them until they are written to memory."
    experimental = True
    save_command = ""  # keeps the running configuration after a reboot
    save_question = ""  # the yes/no question the save asks, answered only because the user approved the save
    save_confirmed = r"(?!)"  # text that proves it was saved
    save_check = ""  # otherwise, read this and compare it with the running configuration
    save_same = ""  # or look for this in its answer
    reason_command = ""  # says why the device stopped a port; asked only when it stopped one
    stamp_command = ""  # shows when the configuration last changed, without the configuration itself
    port_command = port_status = port_power = ""  # the same answers as the full commands, for one port
    kind = "switch"
    prompt = ""  # libraries name the prompt style their family uses
    ssh = ""
    trunk_edits = True
    extras = Settings()  # power, speed, edge and voice settings, in this family's words

    def conceal(self, output): return output  # removes secrets before anything is shown or stored

    def clean(self, command, output): return output  # removes what is not part of the answer

    def stamp(self, text): return ""  # when the configuration last changed, or nothing if the device does not say


    @property
    def required(self):
        return (self.version_command, self.running_command, self.status_command, self.vlan_command)

    def matches(self, text): return bool(re.search(self.fingerprint, text, re.I))

    def is_error(self, output):
        return bool(ios.ERROR.search(output) or re.search(r"(?im)^\s*(?:error:|syntax error|invalid (?:command|input)|unknown command|unrecognized command|permission denied|configuration database locked|failed\b)", output))

    def normalize_config(self, text):
        return "\n".join(line.rstrip() for line in text.splitlines() if not re.match(
            r"^(?:Building configuration|Current configuration|! Last configuration|! No configuration change|! NVRAM config|!Time:|# Generated|ntp clock-period |\s*$)", line))

    def validate(self, changes, device):
        if device.driver_id != self.id: raise ValueError("Device/driver mismatch; reconnect.")
        changes.validate(device)
        if self.id in ("juniper_junos", "extreme_exos"):
            names = list((device.vlans | changes.vlans).values())
            if len(names) != len(set(names)):
                raise ValueError("VLAN names must be unique on this platform.")
        for patch in changes.ports.values():
            if "description" in patch and self.id != "cisco_ios": quoted(patch["description"])

    def full_name(self, name): return name  # tables often shorten port names

    def expand(self, text, known): return [text]  # the ports a line of configuration is about

    def finish_device(self, outputs, ports, vlans, hostname, model="Unknown model", version="Unknown version", lines=None):
        if not self.matches(outputs[self.version_command]):
            raise ValueError(f"Device identity does not match {self.label}; no configuration is allowed.")
        if not ports or not vlans or all(p.status == "unknown" for p in ports.values()):
            raise ValueError(f"{self.label}: required port/VLAN output was not recognized. Discovery stopped.")
        power, offered = self.extras.power, self.capabilities
        table = outputs.get(power["command"], "") if power else ""
        self.extras.read(ports, lines or {}, outputs[self.running_command], "" if self.is_error(table) else table, self.full_name, lambda text: self.expand(text, ports.keys()), vlans)
        if power and all(p.config["poe"] is None for p in ports.values()): offered = offered - {"poe"}
        for p in ports.values():
            if p.status == "unknown": p.manageable = False
            for key in set(p.config) - self.capabilities: p.config[key] = None
            p.vlan = "trunk" if p.config["mode"] == "trunk" else str(p.config["access_vlan"])
        warnings = [f"Optional discovery unavailable: {cmd}" for cmd in self.optional if not (power and cmd == power["command"]) and self.is_error(outputs.get(cmd, ""))]
        if self.experimental: warnings.append(f"{self.label}: experimental driver; not hardware-qualified.")
        return Device(hostname, model, version, dict(sorted(ports.items(), key=lambda item: natural_key(item[0]))),
                      vlans, outputs[self.running_command], outputs, warnings, self.id, self.label,
                      offered, self.interface_pattern, self.persistence, choices=self.extras.choices, trunk_edits=self.trunk_edits)

    def identity(self, text):
        model = re.search(r"(?im)^\s*(?:Model(?: Number)?|Product Name|Platform)\s*:\s*(\S+)", text)
        version = re.search(r"(?im)(?:Software (?:image )?version|OS Version|Version|Junos)\s*[: ]\s*([\w.()/-]+)", text)
        return model[1] if model else "Unknown model", version[1] if version else "Unknown version"

    def prepare(self, service, changes, device): pass  # reads anything else the commands for these changes depend on

    def deploy(self, service, preview):
        for command in preview.commands: service.execute(command)

    def recover(self, service): service.execute("end")

    def verify(self, changes, after): return ios.verify(changes, after)

    def vlan_intent(self, patch, port, device, changes):
        desired = port.config | patch
        mode = desired["mode"]
        if mode not in ("access", "trunk"): raise ValueError("Select access or trunk mode explicitly.")
        if "access_vlan" in patch and mode != "access": raise ValueError("Access VLAN edits require access mode.")
        if ("native_vlan" in patch or "allowed_vlans" in patch) and mode != "trunk":
            raise ValueError("Native/allowed VLAN edits require trunk mode.")
        native = desired["access_vlan"] if mode == "access" else desired["native_vlan"]
        if native not in device.vlans and native not in changes.vlans:
            raise ValueError("Select an existing/staged native or access VLAN explicitly.")
        tagged = set() if mode == "access" else vlan_set(desired["allowed_vlans"])
        return desired, native, tagged


class CiscoIOS(Driver):
    id = "cisco_ios"
    label = "Cisco IOS / IOS-XE"
    fingerprint = r"Cisco.*(?:IOS|Internetwork Operating)"
    status_command = "show interfaces status"
    vlan_command = "show vlan brief"
    optional = ("show inventory", "show switch", "show power inline")
    live = ("show power inline",)
    neighbor_commands = ("show cdp neighbors detail", "show lldp neighbors detail", "show lldp neighbors")
    address_commands = ("show mac address-table", "show mac-address-table")
    capabilities = frozenset(Port("unused").config)
    interface_pattern = Device.__dataclass_fields__["interface_pattern"].default
    reason_command = port_errors.COMMAND
    experimental = False
    save_command, save_confirmed = "write memory", r"\[OK\]"
    stamp_command = "show running-config | include configuration change"
    port_command, port_status, port_power = "show running-config interface {}", "show interfaces {} status", "show power inline {}"

    def clean(self, command, output):
        """Log messages can be printed in the middle of an answer. They are not part of it."""
        output = "\n".join(line for line in output.splitlines() if not ios.LOG_LINE.match(line))
        at = re.search(r"(?m)^.*Current configuration : ", output) if command == self.running_command else None
        return output[at.start():] if at else output

    def normalize_config(self, text): return super().normalize_config(self.clean(self.running_command, text))

    def stamp(self, text):
        found = re.search(r"(?m)^! Last configuration change at .*\S", text)
        return found[0] if found else ""

    def matches(self, text):
        return super().matches(text) and not re.search(r"NX-OS|Nexus Operating", text, re.I)

    def parse(self, outputs): return ios.parse_device(outputs)

    def prepare(self, service, changes, device):
        for name in {n: 1 for n, patch in changes.ports.items() if patch.get("mode") == "trunk"} | dict.fromkeys(touched(device, changes)):
            if name not in device.ports: continue
            found = re.search(r"(?im)^\s*Administrative Trunking Encapsulation:\s*(\S+)", service.execute(f"show interfaces {name} switchport | include Administrative Trunking", required=False))
            if found: device.ports[name].metadata["encapsulation"] = found[1].lower()

    def commands(self, changes, device):
        self.validate(changes, device)
        return ios.commands(changes, device)

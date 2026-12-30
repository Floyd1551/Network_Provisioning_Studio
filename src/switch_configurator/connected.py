"""Neighbors and learned addresses per port, from any supported family's show output. No GUI dependencies."""
from dataclasses import dataclass
import re
from .model import Neighbor, Address

MAC = re.compile(r"(?<![\w.:-])(?:[0-9A-Fa-f]{4}(?:\.[0-9A-Fa-f]{4}){2}|[0-9A-Fa-f]{4}(?:-[0-9A-Fa-f]{4}){2}|[0-9A-Fa-f]{6}-[0-9A-Fa-f]{6}|[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5})(?![\w.:-])")
ERROR = re.compile(r"(?im)^\s*(?:%(?![A-Z0-9_]+-\d-)|error\b|invalid|unknown command|syntax error|unrecognized|.*\b(?:cdp|lldp) is (?:not enabled|disabled))")
FIELDS = {"device id": "name", "system name": "name", "chassis id": "chassis", "port id": "port", "platform": "platform",
          "system description": "platform", "ip address": "address", "ip": "address", "ipv4 address": "address",
          "management address": "address", "management address value": "address", "local intf": "local", "local interface": "local", "local port id": "local", "local port": "local",
          "system capabilities": "abilities", "enabled capabilities": "abilities", "capabilities": "abilities"}
EMPTY = {"", "-", "--", "n/a", "null", "not advertised", "- not advertised", "not received"}


@dataclass
class Links:
    neighbors: dict | None  # None when no neighbor protocol could be read
    addresses: dict | None


class Lookup:
    """Match the many spellings of a port name (Gi1/0/1, Eth1/1, ge-0/0/0.0, Po1) to discovered ports."""
    def __init__(self, device):
        self.index, self.channels, self.aliases, self.links = {}, {}, device.aliases, device.links
        for name in device.ports:
            prefix, number = self.split(name)
            self.index.setdefault(number, []).append((prefix, name))
        current = None
        for line in device.running.splitlines():
            if line.startswith("interface "): current = self.port(line[10:])
            elif line and not line[0].isspace(): current = None
            match = re.match(r"\s+(?:channel-group|lag|port link-aggregation group) (\d+)\b", line)
            if current and match: self.channels.setdefault(match[1], []).append(current)

    @staticmethod
    def split(value):
        match = re.fullmatch(r"([a-z-]*)(\d[\d/:.]*)", re.sub(r"\s", "", value).lower())
        return (match[1], match[2]) if match else ("", value.lower())

    def port(self, value):
        for text in (value, re.sub(r"\.\d+$", "", value)):
            prefix, number = self.split(text)
            prefix = self.aliases.get(prefix, prefix)
            for full, name in self.index.get(number, ()):
                if prefix == full or (prefix and full.startswith(prefix)) or (prefix == "ten-" and full.startswith("ten")): return name
        return None

    def members(self, value):
        """Return (ports, channel name)."""
        value = value.strip(",;")
        port = self.port(value)
        if port: return [port], ""
        named = self.links.get("channels", {}).get(value.lower())
        if named: return named, value
        match = re.fullmatch(r"(?:po|port-channel|lag|bagg|bridge-aggregation)(\d+)", value, re.I)
        return (self.channels.get(match[1], []), value) if match else ([], "")


def value_of(text):
    text = text.strip().strip('"').strip()
    return "" if text.lower() in EMPTY else text


def detail_records(text, lookup):
    """Records made of 'key: value' lines: Cisco CDP and LLDP, NX-OS, EOS and JetStream."""
    records, record, local, pending = [], {}, "", None
    def start(port=""):
        nonlocal record
        if record: records.append(record)
        record = {"local": port} if port else {}
    for raw in text.splitlines():
        line = re.sub(r"^\s*[-+]\s+", "", raw).strip()
        if re.fullmatch(r"-{8,}", line): start(); pending = None; continue
        heading = re.match(r"Interface (\S+) detected|LLDP neighbor-information of port \d+\[([^\]]+)\]|(\S+) has \d+ neighbors?(?:\(s\))?:?$", line)
        if heading or (line.endswith(":") and lookup.port(line[:-1])):
            local = lookup.port((heading[1] or heading[2] or heading[3]) if heading else line[:-1]) or ""; start(local); continue
        if local and re.match(r"Neighbor (?:index )?\S+", line): start(local); continue
        match = re.match(r"Interface:\s*([^,]+),\s*Port ID \(outgoing port\):\s*(.*)", line)
        if match:
            record["local"], record["port"] = lookup.port(match[1]) or "?", match[2].strip(); continue
        if pending and line and ":" not in line: record.setdefault(pending, line[:80]); pending = None; continue
        key, colon, value = line.partition(":")
        key = re.sub(r"\s*\([^()]*\)$", "", key.strip())
        name = FIELDS.get(key.lower()) if colon else None
        if not name: continue
        if key.lower() in ("local port", "local interface"): local = lookup.port(value) or "?"; start(local); continue
        if key.strip().lower() == "device id" or (name == "chassis" and "chassis" in record): start(local)
        value = value_of(value)
        if name == "platform" and (told := re.search(r", +Capabilities: *(.+)", value)): record.setdefault("abilities", told[1].strip())
        if name == "platform": value = value.split(",  Capabilities")[0].split(", Capabilities")[0][:80]
        if name == "local": value = lookup.port(value) or "?"
        pending = name if name == "platform" and not value else None
        if value: record.setdefault(name, value)
    start()
    return records


HEADINGS = {"port": "local", "localport": "local", "deviceid": "chassis", "chassisid": "chassis", "portid": "port", "systemname": "name", "sysname": "name"}


def ruled_records(text, lookup):
    """Tables whose columns are marked by a line of dashes, with long values wrapped onto the next line."""
    records, columns, before = [], None, ""
    for line in text.splitlines():
        if re.fullmatch(r"[-+|\s]+", line) and len(re.findall(r"-{2,}", line)) >= 3:
            spans = [m.span() for m in re.finditer(r"-+", line)]
            columns = [(HEADINGS.get(re.sub(r"[\s|-]", "", before[a:b]).lower()), a, b) for a, b in spans]
        elif columns:
            cells = {name: line[a:b].strip() for name, a, b in columns if name}
            port = lookup.port(cells.get("local", ""))
            if port: records.append({k: value_of(v) for k, v in cells.items() if value_of(v)} | {"local": port})
            elif records and not cells.get("local"):
                for name, more in cells.items():
                    if more: records[-1][name] = records[-1].get(name, "") + more
        before = line
    return records


COLUMNS = {"local": r"^(?:local[- ]port|loc portid|local interface)$", "chassis": r"chassis", "port": r"^(?:port-id|rem port id|port info|port id)$",
           "name": r"^(?:sys-name|rem host name|system name)$"}


def table_records(text, lookup):
    """One neighbor per line: AOS-CX, OS10, Junos, EXOS and the brief Cisco table."""
    records, header = [], None
    for line in text.splitlines():
        cisco = re.match(r"^(\S.*?)\s*((?:Gi|Te|Fa|Tw|Fo|Hu|Eth?)\d[\d/]*)\s+\d+\s+(?:[A-Za-z](?:,\s*[A-Za-z])*\s{2,})?(\S.*?)\s*$", line)
        exos = re.match(r"^(\d+(?::\d+)?)\s+(?:\(\S+\))?([0-9A-Fa-f:.]{7,})\s+(\S.*?)\s+\d+\s+\d+(?:\s+(\S.*?))?\s*$", line)
        found = [(m.group().strip(), m.start()) for m in re.finditer(r"\S+(?: \S+)*", line)]
        names = {field: i for field, pattern in COLUMNS.items() for i, (cell, _) in enumerate(found) if re.search(pattern, cell, re.I)}
        if "local" in names and "chassis" in names: header = (names, [start for _, start in found]); continue
        if header:
            names, starts = header
            cells = [cell for cell, _ in found]
            if len(cells) != len(starts): cells = [line[a:b].strip() for a, b in zip(starts, starts[1:] + [None])]
            port = lookup.port(cells[names["local"]]) if cells and cells[names["local"]] else None
            if port: records.append({"local": port} | {f: value_of(cells[i]) for f, i in names.items() if f != "local" and value_of(cells[i])})
        elif cisco and lookup.port(cisco[2]): records.append({"local": lookup.port(cisco[2]), "name": cisco[1], "port": cisco[3]})
        elif exos and lookup.port(exos[1]):
            records.append({"local": lookup.port(exos[1]), "chassis": exos[2], "port": exos[3], "name": value_of(exos[4] or "")})
    return records


def merge(records):
    """CDP and LLDP often describe the same device; keep it once with every known detail."""
    result = {}
    for record in records:
        name = re.sub(r"\([\w-]+\)$", "", record.get("name") or record.get("chassis") or record.get("port") or "Unknown device")
        item = Neighbor(name, record.get("port", ""), record.get("platform", ""), record.get("address", ""), record.get("abilities", ""))
        found = result.setdefault(record["local"], [])
        host = lambda n: n.name.split(".")[0].lower() if not MAC.fullmatch(n.name) else n.name.lower()
        same = next((n for n in found if host(n) == host(item) or (n.address and n.address == item.address)
                     or (len(host(n)) >= 20 or len(host(item)) >= 20) and (host(n).startswith(host(item)) or host(item).startswith(host(n)))), None)
        if same is None: found.append(item); continue
        for key in ("port", "platform", "address", "abilities"):
            if not getattr(same, key): setattr(same, key, getattr(item, key))
    return result


def neighbors(text, lookup):
    if lookup.links.get("ruled"): return ruled_records(text, lookup)
    records = [r for r in detail_records(text, lookup) if r.get("local", "?") != "?" and len(r) > 1]
    return records or table_records(text, lookup)


def addresses(text, lookup, vlans):
    result, numbers = {}, {name.lower(): str(number) for number, name in vlans.items()}
    row = lookup.links.get("address_row")
    for line in text.splitlines():
        # Where ports are plain numbers, only the column says which number is the VLAN.
        fixed = re.match(row, line) if row else None
        if fixed and not int(fixed["mac"][:2], 16) & 1:
            ports, via = lookup.members(fixed["port"])
            item = Address(fixed["mac"].lower(), fixed.groupdict().get("vlan") or "", via)
            for port in ports: result.setdefault(port, {})[item.mac, item.vlan] = item
        if row: continue
        match = MAC.search(line)
        if not match or int(match[0][:2], 16) & 1: continue  # group addresses are not devices
        before, after = line[:match.start()].split(), line[match.end():].split()
        ports, via = next((found for found in map(lookup.members, reversed(after)) if found[0]), ([], ""))
        tag = re.search(r"\(\s*(\d+)\)", line[match.end():])
        digits = [t for t in reversed(before) if t.isdigit()] or [t for t in after if t.isdigit()]
        named = [numbers[t.lower()] for t in before if t.lower() in numbers]
        vlan = str(int(tag[1])) if tag else named[0] if named else digits[0] if digits else ""
        for port in ports:
            item, seen = Address(match[0].lower(), vlan, via), result.setdefault(port, {})
            seen[item.mac, item.vlan] = item
    return {port: list(seen.values()) for port, seen in result.items()}


def read_links(device, neighbor_outputs, address_outputs):
    lookup = Lookup(device)
    usable = [text for text in neighbor_outputs if not ERROR.search(text)]
    tables = [text for text in address_outputs if not ERROR.search(text)]
    found = {}
    for text in tables:
        for port, items in addresses(text, lookup, device.vlans).items(): found.setdefault(port, []).extend(items)
    return Links(merge(r for text in usable for r in neighbors(text, lookup)) if usable else None, found if tables else None)


def attach(device, links):
    for name, port in device.ports.items():
        if links.neighbors is not None:
            port.neighbors = links.neighbors.get(name, [])
            port.neighbor = ", ".join(n.name for n in port.neighbors) or "None reported"
        if links.addresses is not None: port.addresses = links.addresses.get(name, [])

"""A network on paper: devices, the cables between them and the address plan. No GUI dependencies.

Devices are added by hand, or found by connecting to them. Anything edited by hand is never overwritten.
"""
from dataclasses import asdict, dataclass, field
import ipaddress
import re
import uuid
from .risks import carries_network

KINDS = {"internet": "Internet", "router": "Router", "firewall": "Firewall", "switch": "Switch", "ap": "Wireless access point", "server": "Server", "computer": "Computer",
         "phone": "Phone", "printer": "Printer", "camera": "Camera", "power": "Power equipment", "other": "Other device"}
RANK = {"internet": 0, "firewall": 1, "router": 1, "switch": 2}
WIDTH, HEIGHT = 250, 170  # room for one device when tidying up


@dataclass
class Node:
    name: str
    kind: str = "other"
    model: str = ""
    address: str = ""
    notes: str = ""
    x: float = 0
    y: float = 0
    found: bool = False  # seen by the app, not only planned
    phones: int = 0
    edited: list = field(default_factory=list)  # fields the user typed; reading a device leaves them alone
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


@dataclass
class Link:
    a: str
    b: str
    a_port: str = ""
    b_port: str = ""
    found: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


@dataclass
class Subnet:
    vlan: int
    name: str = ""
    network: str = ""


@dataclass
class Network:
    nodes: list = field(default_factory=list)
    links: list = field(default_factory=list)
    subnets: list = field(default_factory=list)

    def to_dict(self): return asdict(self)

    @classmethod
    def from_dict(cls, data):
        def make(kind, row): return kind(**{key: value for key, value in row.items() if key in kind.__dataclass_fields__})
        return cls([make(Node, row) for row in data.get("nodes", [])], [make(Link, row) for row in data.get("links", [])], [make(Subnet, row) for row in data.get("subnets", [])])

    def node(self, ident): return next((n for n in self.nodes if n.id == ident), None)
    def links_of(self, ident): return [link for link in self.links if ident in (link.a, link.b)]

    def remove(self, ident):
        self.nodes = [n for n in self.nodes if n.id != ident]
        self.links = [link for link in self.links if ident not in (link.a, link.b, link.id)]


def host(name): return re.sub(r"\(.*?\)$", "", name.strip().lower()).split(".")[0]


def port_key(name):
    """Cisco writes one port as GigabitEthernet1/0/1, Gig 1/0/1 and Gi1/0/1."""
    match = re.fullmatch(r"([a-z-]*?)[ -]*(\d.*)", name.strip().lower())
    return match[1][:2] + match[2] if match else name.strip().lower()


def bare(address): return address.split("/")[0].strip()


def find(network, name, address=""):
    wanted = host(name)
    for node in network.nodes:
        if wanted and host(node.name) == wanted: return node
    for node in network.nodes:
        if address and bare(node.address) == bare(address): return node


def place(network, near=None):
    """A free spot, below a device when there is one."""
    x, y = (near.x, near.y + HEIGHT) if near else (0, 0)
    taken = [(n.x, n.y) for n in network.nodes]
    for step in range(400):
        spot = x + (step + 1) // 2 * WIDTH * (-1 if step % 2 else 1)
        if not any(abs(spot - a) < WIDTH * .9 and abs(y - b) < HEIGHT * .6 for a, b in taken): return spot, y
    return x, y


def fill(node, **values):
    for key, value in values.items():
        if value and key not in node.edited: setattr(node, key, value)


def kind_of(neighbor):
    codes, words = set(re.findall(r"\b[a-z]\b", neighbor.abilities.lower())), f"{neighbor.abilities} {neighbor.platform}".lower()
    if re.search(r"phone|\bsep[0-9a-f]{12}\b", f"{words} {neighbor.name.lower()}") or "t" in codes: return "phone"
    if "w" in codes or re.search(r"wlan|access point|\bair-|aironet", words) or re.search(r"(?:^|[-_])w?ap\d*(?:[-_]|$)", host(neighbor.name)): return "ap"
    if re.search(r"switch|catalyst|nexus|ws-c|procurve|bridge", words) or "b" in codes: return "switch"
    if "r" in codes or "router" in words: return "router"
    return "switch" if carries_network(neighbor) else "other"


def device_kind(device):
    ident = (getattr(device, "driver_id", "") or getattr(device, "platform", "")).lower()
    if getattr(device, "kind", "") == "power": return "power"
    if getattr(device, "kind", "") in ("wireless", "console", "other"): return "other"
    if re.search(r"forti|panos|pan-os|check ?point|sonic", ident): return "firewall"
    if hasattr(device, "interfaces"): return "router"
    return "switch"


def own_address(device):
    match = re.search(r"(?m)^\s+ip address (\d+\.\d+\.\d+\.\d+)[ /](\d+(?:\.\d+\.\d+\.\d+)?)", getattr(device, "running", ""))
    if match:
        try: return str(ipaddress.IPv4Interface(f"{match[1]}/{match[2]}"))
        except ValueError: pass
    return ""


def merge(network, device):
    """Add a connected device and the neighbors it reported. Returns its place in the network."""
    node = find(network, device.hostname)
    if node is None:
        node = Node(device.hostname); node.x, node.y = place(network); network.nodes.append(node)
    node.found = True
    fill(node, kind=device_kind(device), model=getattr(device, "model", ""), address=own_address(device))
    ports = getattr(device, "ports", {})
    if not isinstance(ports, dict): return node
    phones = set()
    for name, port in ports.items():
        for neighbor in getattr(port, "neighbors", ()):
            kind = kind_of(neighbor)
            if kind == "phone": phones.add(neighbor.name); continue  # counted, because an office can have hundreds
            other = find(network, neighbor.name, neighbor.address)
            if other is node: continue
            if other is None:
                other = Node(neighbor.name, kind); other.x, other.y = place(network, node); network.nodes.append(other)
            if not other.found or not other.model: fill(other, model=neighbor.platform)
            if not other.found: fill(other, kind=kind)
            if not other.address: fill(other, address=neighbor.address)
            other.found = True
            connect(network, node, name, other, neighbor.port)
    if any(getattr(port, "neighbors", ()) for port in ports.values()): node.phones = len(phones)
    return node


def connect(network, node, port, other, other_port):
    """Record a cable the app has seen, reusing one that was planned or seen from the other end."""
    def end(link, ident): return port_key(link.a_port if link.a == ident else link.b_port)
    mine, theirs = port_key(port), port_key(other_port)
    # One socket holds one cable, so whatever was found on this port before has been moved.
    network.links = [l for l in network.links if not (l.found and node.id in (l.a, l.b) and end(l, node.id) == mine and other.id not in (l.a, l.b))]
    between = [l for l in network.links if {l.a, l.b} == {node.id, other.id}]
    link = (next((l for l in between if end(l, node.id) == mine), None) or next((l for l in between if theirs and end(l, other.id) == theirs and not end(l, node.id)), None)
            or next((l for l in between if not l.found and not end(l, node.id) and end(l, other.id) in ("", theirs)), None))
    if link is None: link = Link(node.id, other.id); network.links.append(link)
    if link.a == node.id: link.a_port, link.b_port = port, link.b_port or other_port
    else: link.b_port, link.a_port = port, link.a_port or other_port
    link.found = True


def tidy(network):
    """Lay the devices out in rows, with the internet and routers above the switches and everything else below."""
    near = {n.id: set() for n in network.nodes}
    for link in network.links:
        if link.a in near and link.b in near and link.a != link.b: near[link.a].add(link.b); near[link.b].add(link.a)
    order = sorted(network.nodes, key=lambda n: (RANK.get(n.kind, 3), -len(near[n.id]), n.name.lower()))
    left, placed = 0, set()
    for root in order:
        if root.id in placed: continue
        placed.add(root.id); children, queue, depth = {}, [root.id], {root.id: 0}
        while queue:
            ident = queue.pop(0); children[ident] = []
            for node in order:
                if node.id in near[ident] and node.id not in placed: placed.add(node.id); children[ident].append(node.id); depth[node.id] = depth[ident] + 1; queue.append(node.id)
        # Devices at the end of a cable stand in two staggered rows, so that a full switch does not become one long line.
        leaves = {ident: [c for c in below if not children[c]] for ident, below in children.items()}
        def block(ident): return len(leaves[ident]) if len(leaves[ident]) < 4 else (len(leaves[ident]) + 1) // 2 + .5
        width = {}
        for ident in reversed(list(children)): width[ident] = max(1, sum(width[c] for c in children[ident] if children[c]) + block(ident))
        start, drop = {root.id: left}, {root.id: 0}
        for ident in children:
            at = start[ident]; node = network.node(ident); node.x, node.y = (at + (width[ident] - 1) / 2) * WIDTH, (depth[ident] + drop[ident]) * HEIGHT
            for child in children[ident]:
                if children[child]: start[child], drop[child] = at, 0; at += width[child]
            front = len(leaves[ident]) if len(leaves[ident]) < 4 else (len(leaves[ident]) + 1) // 2
            for index, child in enumerate(leaves[ident]): start[child], drop[child] = (at + index, 0) if index < front else (at + index - front + .5, .75)
        left += width[root.id]


def parse_network(text): return ipaddress.IPv4Network(text.strip(), strict=True)


def suggest_network(network, vlan):
    """A private range that is not used yet. The VLAN number is part of it when it fits, which makes it easy to remember."""
    used = []
    for subnet in network.subnets:
        try: used.append(parse_network(subnet.network))
        except ValueError: pass
    for number in ([vlan] if 0 < vlan < 255 else []) + list(range(1, 255)):
        option = ipaddress.IPv4Network(f"192.168.{number}.0/24")
        if not any(option.overlaps(other) for other in used): return str(option)
    return ""


def suggest_address(network, subnet):
    """The next free address, leaving the first one for the router and the low ones for network equipment."""
    try: space = parse_network(subnet)
    except ValueError: return ""
    used = {bare(node.address) for node in network.nodes}
    for number, address in enumerate(space.hosts()):
        if number and str(address) not in used: return f"{address}/{space.prefixlen}"
        if number > 1000: break
    return ""


def problems(network):
    """What would stop this network from working, in plain words."""
    found, names, addresses = [], {}, {}
    for node in network.nodes:
        names.setdefault(host(node.name), []).append(node.name)
        if node.address:
            try: ipaddress.IPv4Interface(node.address)
            except ValueError: found.append(f"{node.name}: {node.address} is not a complete address. Write it like 192.168.1.2/24."); continue
            addresses.setdefault(bare(node.address), []).append(node.name)
    found += [f"Two devices are called {same[0]}. Give each its own name." for key, same in names.items() if key and len(same) > 1]
    found += [f"{' and '.join(same)} share the address {address}. Each device needs its own." for address, same in addresses.items() if len(same) > 1]
    spaces, vlans = [], set()
    for subnet in network.subnets:
        if subnet.vlan in vlans: found.append(f"VLAN {subnet.vlan} is in the address plan twice.")
        vlans.add(subnet.vlan)
        if not subnet.network: continue
        try: space = parse_network(subnet.network)
        except ValueError: found.append(f"VLAN {subnet.vlan}: {subnet.network} is not a network. Write it like 192.168.10.0/24."); continue
        for vlan, other in spaces:
            if space.overlaps(other): found.append(f"The networks of VLAN {vlan} and VLAN {subnet.vlan} overlap. Give each its own range.")
        spaces.append((subnet.vlan, space))
    if spaces:
        for address, same in addresses.items():
            if not any(ipaddress.IPv4Address(address) in space for _, space in spaces) and ipaddress.IPv4Address(address).is_private: found.append(f"{same[0]}: {address} is outside every network in the address plan.")
    sockets, pairs, parent = {}, {}, {n.id: n.id for n in network.nodes}
    label = {n.id: n.name for n in network.nodes}
    def top(ident):
        while parent[ident] != ident: ident = parent[ident]
        return ident
    for link in network.links:
        if link.a not in label or link.b not in label: continue
        for ident, port in ((link.a, link.a_port), (link.b, link.b_port)):
            if port: sockets.setdefault((ident, port_key(port)), []).append(port)
        pairs.setdefault(frozenset((link.a, link.b)), []).append(link)
    found += [f"{label[ident]}: port {ports[0]} is used by {len(ports)} cables." for (ident, _), ports in sockets.items() if len(ports) > 1]
    for pair, links in pairs.items():
        a, b = sorted(pair, key=lambda i: label[i]) if len(pair) == 2 else (*pair, *pair)
        if len(links) > 1: found.append(f"{label[a]} and {label[b]} are joined by {len(links)} cables. Bundle them as one link (EtherChannel or LACP), or all but one will stay idle.")
        if top(a) == top(b): found.append(f"The cable between {label[a]} and {label[b]} closes a loop. That is fine as a spare path only while spanning tree is on.")
        parent[top(a)] = top(b)
    linked = {ident for link in network.links for ident in (link.a, link.b)}
    if len(network.nodes) > 1: found += [f"{node.name} is not connected to anything." for node in network.nodes if node.id not in linked]
    if len(spaces) > 1 and not any(n.kind in ("router", "firewall") for n in network.nodes): found.append("The plan has several networks but no router or firewall. Something has to pass traffic between them; some switches can.")
    return found


def rows(network):
    """The inventory, one line for each device."""
    label = {n.id: n.name for n in network.nodes}
    result = []
    for node in sorted(network.nodes, key=lambda n: (RANK.get(n.kind, 3), n.name.lower())):
        cables = [f"{(l.a_port if l.a == node.id else l.b_port) or 'any port'} to {label.get(l.b if l.a == node.id else l.a, '?')}" for l in network.links_of(node.id)]
        result.append([node.name, KINDS.get(node.kind, "Other device"), node.model, node.address, "Found" if node.found else "Planned", "; ".join(cables), node.notes + (f" ({node.phones} phone{'s' * (node.phones != 1)})" if node.phones else "")])
    return result


COLUMNS = ["Name", "Type", "Model", "Address", "Status", "Connected to", "Notes"]

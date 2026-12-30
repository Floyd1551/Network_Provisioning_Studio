"""Infer front-panel positions from interface names. No GUI dependencies."""
from dataclasses import dataclass, field
import re
from .model import natural_key

SHORT = (("10GigabitEthernet", "10G"), ("2.5GigabitEthernet", "2.5G"), ("XGigabitEthernet", "XGE"), ("Ten-GigabitEthernet", "XGE"), ("Twenty-FiveGigE", "WGE"), ("FortyGigE", "FGE"), ("TenGigabitEthernet", "Te"), ("TwoGigabitEthernet", "Tw"), ("FortyGigabitEthernet", "Fo"), ("ten-gigabitEthernet ", "Te"),
         ("gigabitEthernet ", "Gi"), ("fastEthernet ", "Fa"), ("GigabitEthernet", "Gi"), ("FastEthernet", "Fa"), ("HundredGigE", "Hu"),
         ("Ethernet", "Eth"), ("ethernet", "Eth"))
STANDARD = {8, 12, 16, 24, 32, 36, 48, 64}
BASES = (48, 24, 16, 12, 8)


@dataclass
class Cell:
    name: str
    label: str
    number: int
    lane: int = 0
    row: int = 0
    column: int = 0


@dataclass
class Group:
    title: str
    cells: list
    uplink: bool = False
    columns: int = 1


@dataclass
class Member:
    title: str
    groups: list = field(default_factory=list)


def short(name):
    for full, brief in SHORT:
        if name.startswith(full): return brief + name[len(full):]
    return name


def locate(name, driver, fixed):
    """Return (family, unit, module, number, lane, kind), or None when the name has no known shape."""
    match = re.fullmatch(r"((?:(?:10|2\.5)(?=G))?[A-Za-z-]*?)\s*(\d+(?:[/:]\d+)*)", name)
    if not match: return None
    family, n = match[1], [int(v) for v in re.split("[/:]", match[2])]
    if driver == "arista_eos":
        if len(n) == 1: return family, 0, 0, n[0], 0, "Slot"
        if len(n) == 2: return (family, 0, 0, n[0], n[1], "Slot") if fixed else (family, n[0], 0, n[1], 0, "Slot")
        return (family, n[0], 0, n[1], n[2], "Slot") if len(n) == 3 else None
    if len(n) == 1: return family, 0, 0, n[0], 0, "Slot"
    if len(n) == 2: return family, n[0], 0, n[1], 0, "Slot"
    if driver == "cisco_nxos" and len(n) == 3:
        return (family, n[0], n[1], n[2], 0, "FEX") if n[0] >= 100 else (family, n[0], 0, n[1], n[2], "Slot")
    if len(n) in (3, 4): return family, n[0], n[1], n[2], n[3] if len(n) == 4 else 0, "Switch"
    return None


def place(cells, zero_based):
    """Two rows, lowest number top left. Breakout lanes are laid out in order instead of by number."""
    base = 0 if zero_based else 1
    lanes = any(c.lane for c in cells)
    offset = (min(c.number for c in cells) - base) // 2 * 2 + base
    for index, cell in enumerate(cells):
        position = index if lanes else cell.number - offset
        cell.row, cell.column = position % 2, position // 2
    return max(c.column for c in cells) + 1


def title(cells):
    first, last = short(cells[0].name), cells[-1].label
    return first if len(cells) == 1 else f"{first}–{last}"


def layout(names, driver):
    names = sorted(names, key=natural_key)
    eos = [re.fullmatch(r"Ethernet(\d+)(?:/(\d+))?", n) for n in names]
    # On a fixed Arista switch Ethernet49/1 is a lane; on a chassis it is slot 49, port 1.
    fixed = any(m and not m[2] for m in eos) or all(int(m[2]) <= 4 for m in eos if m and m[2])
    units, other = {}, []
    for name in names:
        spot = locate(name, driver, fixed)
        if spot is None: other.append(name); continue
        family, unit, module, number, lane, kind = spot
        cell = Cell(name, f"{number}/{lane}" if lane else str(number), number, lane)
        units.setdefault((unit, kind), {}).setdefault(module, {}).setdefault(family, []).append(cell)
    members = []
    for (unit, kind), modules in sorted(units.items()):
        banks = []
        for module, families in sorted(modules.items()):
            # Types that continue one numbering share a bank; types that reuse numbers get their own.
            lines = []
            for cells in sorted(families.values(), key=len, reverse=True):
                for line in lines:
                    if {c.number for c in cells}.isdisjoint(c.number for c in line): line += cells; break
                else: lines.append(list(cells))
            banks += [sorted(line, key=lambda c: (c.number, c.lane)) for line in lines]
        main = max(banks, key=len)
        front, uplinks = [], []
        for bank in banks:
            if bank is not main and len(bank) < 12: uplinks.append(bank); continue
            zero = bank[0].name.startswith(("ge-", "xe-", "et-"))
            count = bank[-1].number + zero
            base = 0 if count in STANDARD else next((b for b in BASES if 0 < count - b <= 8), 0)
            ordinary = [c for c in bank if not base or c.number + zero <= base]
            if ordinary: front.append(ordinary)
            if len(ordinary) < len(bank): (uplinks if ordinary else front).append([c for c in bank if c not in ordinary])
        member = Member(f"{kind} {unit}")
        for cells, uplink in [(c, False) for c in front] + [(c, True) for c in uplinks]:
            group = Group(title(cells), cells, uplink)
            group.columns = place(cells, cells[0].name.startswith(("ge-", "xe-", "et-")))
            member.groups.append(group)
        members.append(member)
    if other:
        cells = [Cell(name, name, i + 1) for i, name in enumerate(other)]
        members.append(Member("Other", [Group("Other ports", cells, False, place(cells, False))]))
    if len(members) == 1: members[0].title = ""
    return members

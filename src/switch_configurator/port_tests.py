"""Find a port or a device, and test ports, cables and SFP modules. No GUI dependencies.

Everything here only reads, except the cable test, which can interrupt the link and is run only when the user asks for it.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import ipaddress
import re
import subprocess
import sys
import time
from .connected import MAC
from .model import interface_name
from .panel_layout import short
from .port_errors import explain
from .risks import carries_network, plain_mac
from .wording import plural, when

LEVELS = {"good": "Good", "watch": "Keep an eye on it", "bad": "Needs attention", "unknown": "Not known"}
ORDER = ("unknown", "good", "watch", "bad")
OPTICS = "show interfaces transceiver detail"
NUMBER = r"-?\d+(?:\.\d+)?"
PORT = r"[A-Z][A-Za-z]{1,2}\d+(?:/\d+){1,2}"
KINDS = {"temperature": ("Temperature", "°C"), "voltage": ("Voltage", "V"), "current": ("Laser current", "mA"), "tx": ("Light sent", "dBm"), "rx": ("Light received", "dBm")}
FADED = 3  # dB; this much less is half the light


@dataclass
class Result:
    level: str = "good"
    lines: list = field(default_factory=list)

    def add(self, level, text): self.level = max(self.level, level, key=ORDER.index); self.lines.append(text)


# ---- SFP modules

@dataclass
class Reading:
    kind: str
    value: float | None
    limits: tuple = ()  # high alarm, high warning, low warning, low alarm
    lane: str = ""
    mark: str = ""

    @property
    def level(self):
        if self.value is None: return "unknown"
        worst = {"++": "bad", "--": "bad", "+": "watch", "-": "watch"}.get(self.mark, "good")
        # Some modules report only zeros as limits. Those say nothing.
        if len(self.limits) != 4 or None in self.limits or not self.limits[0] > self.limits[3]: return worst if self.mark else "unknown"
        high, warm, cool, low = self.limits
        now = "bad" if self.value > high or self.value < low else "watch" if self.value > warm or self.value < cool else "good"
        return max(worst, now, key=ORDER.index)

    @property
    def side(self): return "high" if self.mark.startswith("+") or len(self.limits) == 4 and self.limits[1] is not None and self.value is not None and self.value > self.limits[1] else "low"


@dataclass
class Module:
    port: str
    type: str = ""
    part: str = ""
    serial: str = ""
    readings: list = field(default_factory=list)

    def lowest(self, kind): return min((r.value for r in self.readings if r.kind == kind and r.value is not None), default=None)


def port_types(status):
    """The last column of the port table, which names the plug or module."""
    found = {}
    for line in status.splitlines():
        match = re.match(r"^(\S+)\s+.*?\s(?:connected|notconnect|disabled|err-disabled|inactive|suspended|monitoring|sfpAbsent)\s+\S+\s+\S+\s+\S+\s*(.*)$", line)
        if match: found[interface_name(match[1])] = match[2].strip()
    return found


UNKNOWN = "unknown"  # what a Catalyst 3750-X reports for a module it does not recognize


def is_module(kind): return kind.lower() == UNKNOWN or bool(re.search(r"SFP|GBIC|XFP|\bX2\b|Base-?(?:SX|LX|LH|ZX|EX|BX|FX|SR|LR|ER|ZR|CU|CX)", kind, re.I)) and not re.search(r"not present|absent|no (?:gbic|transceiver|module)", kind, re.I)


def read_optics(text):
    """{port: [Reading]} from the transceiver table. Older software leaves out some columns and tables."""
    found, kind = {}, ""
    for line in text.splitlines():
        row = re.match(rf"^\s*({PORT})\s+(.+)$", line)
        if not row:
            for key, pattern in (("tx", "Transmit Power"), ("rx", "Receive Power"), ("temperature", r"^\s*Temperature\b"), ("voltage", r"^\s*Voltage\b"), ("current", r"^\s*Current\b")):
                if re.search(pattern, line): kind = key
            continue
        cells = re.sub(r"\([^)]*\)", " ", row[2]).split()
        if not kind or len(cells) < 5: continue
        number = lambda text: float(text) if re.fullmatch(NUMBER, text) else None
        limits, rest = tuple(map(number, cells[-4:])), cells[:-4]
        mark = rest.pop() if len(rest) > 1 and re.fullmatch(r"\+\+?|--?", rest[-1]) else ""
        stuck = re.fullmatch(rf"({NUMBER})(\+\+?|--?)", rest[-1])
        value, mark = (stuck[1], stuck[2]) if stuck else (rest[-1], mark)
        found.setdefault(interface_name(row[1]), []).append(Reading(kind, number(value), limits, rest[0] if len(rest) > 1 and rest[0].isdigit() else "", mark))
    return found


def modules(status, inventory, optics):
    """Every module the switch knows of, with or without readings."""
    parts = {}
    for name, part, serial in re.findall(r'(?m)^NAME: "([^"]+)".*\n\s*PID: *(.*?) *,.*?SN: *(\S*)', inventory): parts[interface_name(name)] = (part, serial)
    readings, found = read_optics(optics), {}
    types = port_types(status)
    for port, kind in types.items():
        if is_module(kind) or port in readings or port in parts: found[port] = Module(port, kind, *parts.get(port, ("", "")), readings.get(port, []))
    return found


def judge_module(module, status, earlier=()):
    """earlier holds [stamp, light received, light sent] of the same module in the same port."""
    result = Result("unknown" if not any(r.level != "unknown" for r in module.readings) else "good")
    if module.type.lower() == UNKNOWN: result.add("watch", "The switch does not recognize what is plugged in here. It may be a module of another brand, one this switch does not support, or one that is not seated well. Take it out and put it back, then try a module that this switch supports."); return result
    if not module.readings:
        result.add("unknown", "This module or this switch does not report readings, so its health cannot be judged. That is normal for copper modules and many older or low-cost ones.")
        return result
    off = status == "disabled"
    for r in module.readings:
        lane = f" on lane {r.lane}" if r.lane else ""
        title, unit = KINDS[r.kind]
        if r.kind == "rx" and status != "connected" and (r.value is None or r.value <= -30 or r.level == "bad" and r.side == "low"):
            result.add("watch", f"No usable light arrives{lane}. Check that the other end is on, that both fibers are plugged in, and that the two fibers are not swapped."); continue
        if off and r.kind in ("tx", "current"): continue  # a port that is turned off sends no light
        if r.level not in ("watch", "bad"): continue
        why = {"rx": {"low": "The light is too weak. Clean the fiber ends, look for sharp bends, and check the module at the other end.", "high": "The light is too strong for this module. Long-range modules on a short fiber need an attenuator, or they can be damaged."},
               "tx": {"low": "This module sends too little light. It is probably wearing out, so replace it.", "high": "This module sends more light than it should. Replace it."},
               "current": {"low": "The laser draws too little current. Replace the module if the link gives trouble.", "high": "The laser needs more current than it should, which often comes before a failure. Keep a spare module ready."},
               "temperature": {"low": "The module is colder than it is made for.", "high": "The module is too hot. Check the switch's fans and the air around it."},
               "voltage": {"low": "The module gets too little voltage. Try it in another port to see whether the module or the switch is at fault.", "high": "The module gets too much voltage. Try it in another port to see whether the module or the switch is at fault."}}[r.kind][r.side]
        result.add(r.level, f"{title}{lane} is {'too ' if r.level == 'bad' else ''}{r.side}: {r.value:g} {unit}. {why}")
    now = module.lowest("rx")
    past = [(stamp, light) for stamp, light, _ in earlier if light is not None and light > -30]
    if now is not None and past and status == "connected":
        stamp, best = max(past, key=lambda x: x[1])
        if best - now >= FADED: result.add("watch", f"It receives {best - now:.1f} dB less light than on {when(stamp)}. A loss of 3 dB is half the light. Clean the fiber ends and check for bends.")
    if not result.lines: result.lines.append("All readings are within the module's own limits." if result.level == "good" else "The module reports values but no usable limits, so they cannot be judged.")
    return result


def history_key(device, module): return "|".join((device.hostname, device.model, module.port, module.serial))


def read_modules(service, device):
    """[(Module, port status, Result)]. The light levels are kept, so that a slow loss shows up later."""
    need_ios(device)
    status = service.read(service.driver.status_command)
    optics = service.read(OPTICS, required=False)
    inventory = service.read("show inventory", required=False)
    kept, stamp, found = service.store.setting("optics", {}), datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), []
    states = {interface_name(m[1]): m[2] for line in status.splitlines() if (m := re.match(r"^(\S+)\s+.*?\s(connected|notconnect|disabled|err-disabled|inactive|suspended|monitoring|sfpAbsent)\s", line))}
    for port, module in modules(status, inventory, optics).items():
        key = history_key(device, module); earlier = kept.get(key, [])
        found.append((module, states.get(port, "unknown"), judge_module(module, states.get(port, "unknown"), earlier)))
        if module.lowest("rx") is not None:
            kept[key] = (earlier[:1] + earlier[1:][-28:]) + [[stamp, module.lowest("rx"), module.lowest("tx")]]
    service.store.set_setting("optics", kept)
    return found


# ---- One port

COUNTERS = {"input": r"(\d+) input errors", "crc": r"(\d+) CRC", "runts": r"(\d+) runts", "giants": r"(\d+) giants", "late": r"(\d+) late collision", "drops": r"Total output drops: (\d+)",
            "packets_in": r"(\d+) packets input", "packets_out": r"(\d+) packets output"}


def read_counters(text): return {key: int(match[1]) for key, pattern in COUNTERS.items() if (match := re.search(pattern, text))}


def judge_port(port, first, second, seconds):
    result = Result()
    if port.status == "err-disabled": result.add("bad", "The switch stopped this port. " + (explain(port.metadata["stopped"]) if port.metadata.get("stopped") else "The reason was not read.")); return result
    if port.status == "disabled": result.add("unknown", "This port is turned off, so there is nothing to test."); return result
    if port.status != "connected": result.add("unknown", "There is no link. Check that the device is on and that both ends of the cable are plugged in. The cable test can show whether the cable itself is broken."); return result
    if "packets_in" not in second: result.add("unknown", "The switch's error counters were not recognized."); return result
    grew = {key: second[key] - first.get(key, second[key]) for key in second}
    if any(n < 0 for n in grew.values()): grew = dict.fromkeys(grew, 0)  # someone cleared the counters meanwhile
    damaged, total = max(grew.get("crc", 0), grew.get("input", 0)), max(second.get("crc", 0), second.get("input", 0))
    half = port.metadata.get("live_duplex", "").endswith("half")
    if grew.get("late"): result.add("bad", "Late collisions are happening now. Usually one end has a fixed speed or duplex and the other does not. Set both to auto.")
    if damaged: result.add("bad", f"{plural(damaged, 'damaged frame')} arrived in {seconds} seconds. Try another cable first. Then check that speed and duplex are set the same way at both ends, and try another port.")
    elif total and total / max(1, second["packets_in"]) > 0.0001: result.add("watch", f"{total} damaged frames were counted earlier, but none during this test. The cause may be gone. Test again while the link is busy.")
    elif total: result.add("good", f"{total} damaged frames were counted earlier, which is very few for this much traffic. None arrived during this test.")
    else: result.add("good", "No damaged frames have been counted.")
    if half: result.add("watch", "The link can only send or receive, not both at once (half duplex). Set speed and duplex to auto at both ends.")
    if grew.get("drops"): result.add("watch", f"The switch dropped {plural(grew['drops'], 'frame')} because the link was too busy.")
    result.lines.append(f"Link: {port.speed.removeprefix('a-')} Mbps." if port.speed.removeprefix("a-").isdigit() else f"Link speed: {port.speed}.")
    if not grew.get("packets_in"): result.lines.append("Nothing was received during the test, so it says little about the cable. Test again while the device is in use.")
    return result


def test_port(service, device, name, seconds=10):
    """Read the error counters twice, and the module if there is one. Changes nothing."""
    need_ios(device); known(device, name)
    status = service.read(service.driver.port_status.format(name))
    port = service.driver.parse(device.evidence | {service.driver.status_command: with_line(device.evidence[service.driver.status_command], name, status)}).ports[name]
    port.metadata |= {k: v for k, v in device.ports[name].metadata.items() if k == "stopped"}
    first = read_counters(service.read(f"show interfaces {name}"))
    second = first
    if port.status == "connected":
        service.log(f"[stage] Watching {short(name)} for errors…")
        if not service.transport.simulated: time.sleep(seconds)
        second = read_counters(service.read(f"show interfaces {name}"))
    result = judge_port(port, first, second, seconds)
    if is_module(port_types(status).get(name, "")):
        match = next((r for m, _, r in read_modules(service, device) if m.port == name), None)
        if match:
            for line in match.lines: result.add(match.level if match.level != "unknown" else result.level, "SFP module: " + line)
    return result


def with_line(table, name, answer):
    row = next((line for line in answer.splitlines() if line.split() and interface_name(line.split()[0]) == name), None)
    return "\n".join(row if row and line.split() and interface_name(line.split()[0]) == name else line for line in table.splitlines())


# ---- The cable

@dataclass
class Pair:
    pair: str
    meters: int | None
    margin: int | None
    status: str


def no_cable_test(device, name):
    """Why this port has no cable test, or an empty text."""
    if device.driver_id != "cisco_ios": return "The cable test is available for Cisco IOS and IOS-XE switches only."
    kind = port_types(device.evidence.get("show interfaces status", "")).get(name, "")
    if not name.startswith(("GigabitEthernet", "FastEthernet")) or re.search(r"SFP|GBIC|not present|absent", kind, re.I) or is_module(kind): return "The cable test works on copper ports only, not on SFP ports."
    return ""


def read_cable(text):
    return [Pair(m[1], int(m[2]) if m[2].isdigit() else None, int(m[3]) if m[3] else None, m[4].strip())
            for line in text.splitlines() if (m := re.search(r"Pair ([ABCD])\s+(N/A|\d+)\s*(?:\+/-\s*(\d+)\s*meters)?\s+(?:Pair [ABCD]|N/A)\s+(\S.*)$", line))]


def judge_cable(pairs):
    result = Result()
    if not pairs or all(re.search(r"not (?:completed|supported)|n/a|fail", p.status, re.I) for p in pairs):
        result.add("unknown", "The switch could not measure this cable. Unplug the far end and test again, which usually works better."); return result
    far = lambda p: f"about {p.meters} meters from the switch" + (f" (give or take {p.margin})" if p.margin else "") if p.meters is not None else "at an unknown distance"
    opens = [p for p in pairs if re.search("open", p.status, re.I)]
    if len(opens) == len(pairs) and max(p.meters or 0 for p in opens) - min(p.meters or 0 for p in opens) <= 2 * max([p.margin or 1 for p in opens]):
        result.add("watch", f"All wires end {far(opens[0])}. If nothing is plugged in at the far end, or that device is off, this is normal and tells you the length. Otherwise the cable is cut there or its plug is loose."); return result
    for p in pairs:
        if p in opens: result.add("bad", f"Pair {p.pair} is broken or not connected {far(p)}.")
        elif re.search("short", p.status, re.I): result.add("bad", f"Wires of pair {p.pair} touch each other {far(p)}.")
        elif re.search("impedance", p.status, re.I): result.add("watch", f"Pair {p.pair} changes in quality {far(p)}. Look for a poor joint, a tight bend or two kinds of cable.")
        elif not re.search("normal", p.status, re.I): result.add("unknown", f"Pair {p.pair} was not measured.")
    if any(p.status.lower() != "normal" for p in pairs) and result.level == "bad": result.lines.append("Replace the cable, or put new plugs on it.")
    if not result.lines: result.lines.append("All wires are in order.")
    return result


def cable_commands(name): return [f"test cable-diagnostics tdr interface {name}", f"show cable-diagnostics tdr interface {name}"]


def test_cable(service, device, name, tries=10):
    known(device, name)
    if reason := no_cable_test(device, name): raise ValueError(reason)
    start, show = cable_commands(name)
    answer = service.execute(start, required=False)
    if service.driver.is_error(answer) or re.search(r"not supported", answer, re.I): raise ValueError("This switch or port has no cable test. " + answer.strip().splitlines()[-1].strip("% "))
    pairs = []
    for _ in range(tries):
        if not service.transport.simulated: time.sleep(2)
        pairs = read_cable(service.execute(show, required=False))
        if pairs and not any("not completed" in p.status.lower() for p in pairs): break
    return pairs, judge_cable(pairs)


# ---- Finding things

def need_ios(device):
    if device.driver_id != "cisco_ios": raise ValueError("Port and SFP tests are available for Cisco IOS and IOS-XE switches only, so far.")


def known(device, name):
    if name not in device.ports: raise ValueError(f"{name} is not a port of this switch.")


def states(service, device):
    """Which ports have a link right now. Works on every brand that can be read."""
    command = service.driver.status_command
    return {name: port.status for name, port in service.driver.parse(device.evidence | {command: service.read(command)}).ports.items()}


def watch(service, device, changed, stopped, pause=1):
    """Call changed(port, has a link) each time a link appears or goes away, until stopped() is true."""
    log, service.log = service.log, lambda text: None  # the same table over and over would bury the log
    try:
        before = states(service, device)
        changed("", True)  # ready: the user can start
        while not stopped():
            time.sleep(pause)
            now = states(service, device)
            for name, state in now.items():
                if (state == "connected") != (before.get(name) == "connected"): changed(name, state == "connected")
            before = now
    finally: service.log = log


def pc_mac(address):
    """This computer may know the hardware address behind an IP address."""
    if sys.platform != "win32": return ""
    try: text = subprocess.run(["arp", "-a", address], capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError): return ""
    row = next((line for line in text.splitlines() if line.split()[:1] == [address]), "")
    match = MAC.search(row)
    return match[0] if match else ""


def find_device(service, device, text, local=pc_mac):
    """Say in words where a device is plugged in. text is a name, an IP address or a hardware address."""
    text = text.strip(); wanted = plain_mac(text) if MAC.fullmatch(text) or re.fullmatch(r"[0-9A-Fa-f]{12}", text) else ""
    if not text: raise ValueError("Enter a name, an IP address or a MAC address.")
    ios = device.driver_id == "cisco_ios"
    for name, port in device.ports.items():
        for n in port.neighbors:
            if text.lower() in n.name.lower() or text == n.address: return f"{n.name} is on {name}" + (f", in its port {n.port}." if n.port else ".")
    address = ""
    if not wanted:
        try: address = str(ipaddress.IPv4Address(text))
        except ValueError:
            named = [n for n, p in device.ports.items() if text.lower() in p.config["description"].lower()]
            if named: return f"\"{text}\" is in the description of {', '.join(named[:6])}."
            raise ValueError(f"Nothing called \"{text}\" was found. Try its IP address or MAC address.") from None
        found = MAC.search(service.read(f"show ip arp {address}", required=False)) if ios else None
        wanted = plain_mac(found[0] if found else local(address))
        if not wanted: raise ValueError(f"Neither the switch nor this computer knows which device has {address}. Ping it from this computer, then try again. This works only if the computer is in the same network. Otherwise use its MAC address.")
    dotted = ".".join(wanted[i:i + 4] for i in (0, 4, 8))
    fresh = service.read(f"show mac address-table address {dotted}", required=False) if ios else ""
    from .connected import Lookup
    ports = next((p for line in fresh.splitlines() if MAC.search(line) and plain_mac(MAC.search(line)[0]) == wanted and (p := Lookup(device).members(line.split()[-1])[0])), None)
    if ports is None: ports = [n for n, p in device.ports.items() if any(plain_mac(a.mac) == wanted for a in p.addresses or ())][:1]
    who = f"{text} ({dotted})" if address else dotted
    if not ports: raise ValueError(f"{who} has not been heard on this switch lately. It may be off, idle, or connected somewhere else. Use it for a moment and try again.")
    port = device.ports[ports[0]]; beyond = next((n.name for n in port.neighbors if carries_network(n)), "")
    if beyond or len({a.mac for a in port.addresses or ()}) > 4 or port.vlan == "trunk": return f"{who} is reached through {ports[0]}, which leads to {beyond or 'other network equipment'}. Look there next."
    return f"{who} is on {ports[0]}" + (f" ({port.config['description']})." if port.config["description"] else ".")

"""Point out risky or wasteful settings on a switch, and work out the fix where there is a safe one. No GUI dependencies.

It judges what was read. It never sends anything: a fix is staged and goes through the normal review.
"""
from dataclasses import dataclass, field
import re
from .bundles import member_of
from .first_setup import looks_new
from .model import offered
from .port_errors import REASONS, explain
from .risks import carries_network
from .topology import host, kind_of
from .wording import plural

LEVELS = {"act": "Fix soon", "improve": "Worth improving", "tidy": "Tidy up"}


@dataclass
class Finding:
    key: str
    level: str
    title: str
    why: str
    how: str = ""  # what to do when there is no fix to stage, or besides it
    ports: list = field(default_factory=list)
    fix: dict = field(default_factory=dict)  # port: settings
    vlans: dict = field(default_factory=dict)
    system: dict = field(default_factory=dict)
    chosen: bool = True  # whether the ports start out ticked

    @property
    def fixable(self): return bool(self.fix or self.vlans or self.system)


@dataclass
class Report:
    findings: list
    checked: list
    skipped: list


def check(device, trial=False):
    ports, found, checked, skipped = device.ports, [], [], []
    up = {n: p for n, p in ports.items() if p.status == "connected"}
    ios, running = device.driver_id == "cisco_ios", device.running
    known = any(p.neighbors or p.addresses is not None for p in ports.values())
    def has(pattern): return bool(re.search(r"(?m)^" + pattern, running))
    def network(p): return any(carries_network(n) for n in p.neighbors) or len({a.mac for a in p.addresses or ()}) > 4
    def add(*args, **more): found.append(Finding(*args, **more))

    if trial: add("trial", "act", "Your last change is not written to memory", "A reboot or a power cut would undo it.", "If everything works, choose Write to memory.")

    checked.append("Ports stopped by an error, damaged links and slow links")
    for name, p in ports.items():
        if p.status == "err-disabled":
            add("stopped", "act", f"{name} was stopped by the switch", explain(p.metadata["stopped"]) if p.metadata.get("stopped") else "The switch turned this port off after an error. The reason was not read.", "" if p.metadata.get("stopped") in REASONS else "Remove the cause first. Then turn the port off and on again.", [name])
    half = [n for n, p in up.items() if p.metadata.get("live_duplex", "").endswith("half")]
    if half: add("half", "improve", f"{plural(len(half), 'link')} can only send or receive, not both at once", "This is called half duplex. It is slow and loses traffic, and usually means that one end has a fixed speed while the other end works it out by itself.", "Set speed and duplex to auto at both ends.", half)
    slow = [n for n, p in up.items() if re.fullmatch(r"(?:a-)?100?", p.speed) and re.match(r"(?:Two|Ten)?GigabitEthernet", n) and p.config["speed"] in ("auto", None) and n not in half]
    if slow: add("slow", "improve", f"{plural(len(slow), 'link')} slower than the port allows", "The port can do 1000 Mbps but agreed on 100 or less. That is normal for some phones, printers and cameras. For a computer it often means a damaged cable.", "Try another cable, then see whether the speed goes up.", slow)

    checked.append("VLANs that ports use but the switch does not have")
    missing = {}
    for name, p in ports.items():
        if p.manageable and p.config["mode"] != "trunk":
            for key in ("access_vlan", "voice_vlan"):
                number = p.config[key]
                if isinstance(number, int) and number and number not in device.vlans and not 1002 <= number <= 1005: missing.setdefault(number, []).append(name)
    for number, names in sorted(missing.items()):
        add("vlan", "act", f"VLAN {number} is used but does not exist", "Ports in a VLAN that the switch does not have carry no traffic.", "The fix creates the VLAN. Or move the ports to a VLAN that exists.", names, vlans={number: f"VLAN{number:04d}"})

    if known:
        checked.append("Spare cables that could work as one link")
        same = {}
        for name, p in up.items():
            if p.metadata.get("fixed") or p.vlan == "routed" or member_of(device, name) or p.metadata.get("bundle"): continue
            for n in p.neighbors:
                if carries_network(n): same.setdefault(host(n.name), {})[name] = n.name
        for cables in same.values():
            if len(cables) > 1:
                add("parallel", "improve", f"{len(cables)} separate cables lead to {next(iter(cables.values()))}", "Spanning tree normally keeps all but one of them idle, so you paid for speed you do not get. As a bundle they all work, and one can fail without an outage.",
                    "Select these ports on the front panel and choose Bundle ports. The other device needs the same bundle." if device.bundle_edits else "Bundles cannot be set up here for this brand yet.", list(cables))
    else: skipped.append("What is plugged into the ports was not read, so checks that depend on it were left out. Choose Refresh and check again.")
    if device.bundles:
        checked.append("Bundles that lost a cable")
        for b in device.bundles.values():
            down = [n for n in b.ports if n in ports and ports[n].status != "connected"]
            if down and len(down) < len(b.ports): add("bundle", "act", f"{b.name} is missing {plural(len(down), 'cable')}", "The bundle still works, but slower and with less in reserve.", "Check the cable, and that the other end has the same bundle on the same ports.", down)

    if ios:
        checked.append("Ports that turn into a trunk by themselves")
        loose = [n for n, p in ports.items() if p.manageable and p.config["enabled"] and str(p.config["mode"]).startswith("dynamic")]
        fix = {n: {"mode": "access"} for n in loose if known and n in up and ports[n].vlan.isdigit() and not network(ports[n])}
        if loose: add("dynamic", "improve", f"{plural(len(loose), 'port')} may become a trunk without being told to", "These ports have no fixed mode. A device that asks for it can turn one into a trunk and reach every VLAN.",
                      "The fix sets access mode on ports that have a device now and do not lead to other network equipment. Choose the mode of the others yourself." if fix and len(fix) < len(loose) else "" if fix else "Nothing is plugged in there now, or they lead to other network equipment. Choose Configure port and set access or trunk for each.", loose, fix)

    if device.driver_id in ("cisco_ios", "cisco_nxos") and known:
        checked.append("Loop protection on ports for computers and phones")
        edge = r"spanning-tree portfast (?:edge )?" if ios else "spanning-tree port type edge "
        wide = {"portfast": has(edge + "default"), "bpduguard": has(edge + "bpduguard default")}
        fix = {}
        for name, p in up.items():
            if not p.manageable or p.config["mode"] != "access" or network(p): continue
            patch = {key: offered(device, key, "enabled") for key in ("portfast", "bpduguard") if key in device.capabilities and p.config[key] == "default" and not wide[key]}
            if patch and all(patch.values()): fix[name] = patch
        if fix: add("edge", "improve", f"{plural(len(fix), 'port')} without loop protection", "Computers, phones or similar devices are plugged in here. PortFast lets a device get online right away instead of after about 30 seconds. BPDU Guard stops the port if someone plugs in a switch that takes part in spanning tree, which prevents many accidental loops.",
                    "Untick any port where you plan to connect another switch.", list(fix), fix)
    elif device.driver_id not in ("cisco_ios", "cisco_nxos"): skipped.append("Loop protection is only judged on Cisco IOS and Nexus, because other brands have different defaults.")

    checked.append("Trunks that carry every VLAN, open unused ports and missing descriptions")
    wide_open = [n for n, p in ports.items() if p.config["mode"] == "trunk" and p.config["allowed_vlans"] == "all" and p.manageable]
    if wide_open and len(device.vlans) > 1: add("trunks", "tidy", f"{plural(len(wide_open), 'trunk')} that carry every VLAN", "That includes VLANs you add later, such as one for guests. It works, but a list keeps separate networks apart.", "Choose Configure port and list only the VLANs that the other end needs.", wide_open)
    idle = [n for n, p in ports.items() if p.status == "notconnect" and p.config["enabled"] and p.manageable and p.config["mode"] != "trunk" and not p.config["description"]]
    if idle: add("unused", "tidy", f"{plural(len(idle), 'port')} open with nothing plugged in", "Anyone who can reach the switch or a wall socket can plug in there.", "Tick only the ports you do not need. A port that is turned off stays dead until you turn it on again. A device that is only switched off looks the same as an empty port.", idle, {n: {"enabled": False} for n in idle}, chosen=False)
    named = {}
    for name, p in up.items():
        n = next((n for n in p.neighbors if kind_of(n) != "phone"), None)
        label = re.sub(r"[^A-Za-z0-9 ._/-]+", "", n.name.split(".")[0])[:40].strip() if n else ""  # sent by another device, so only plain characters
        if label and p.manageable and not p.config["description"] and "description" in device.capabilities: named[name] = {"description": "To " + label}
    if named: add("names", "tidy", f"{plural(len(named), 'port')} without a description", "The switch knows what is plugged in. A description keeps that on record for the day the link is down.", "", list(named), named)

    if re.search(r"(?im)^.*\bcommunity\b.*\b(?:public|private)\b", running): add("snmp", "act", "Monitoring uses a password everyone knows", "The SNMP community is \"public\" or \"private\", which is the first thing an intruder tries.", "Remove it in Raw console, or replace it if a monitoring system uses it.")
    checked.append("Well-known monitoring passwords (SNMP)")
    if ios: logins(device, has, add, checked, skipped)
    else: skipped.append("Logins, remote access and the switch's own web page are only checked on Cisco IOS / IOS-XE.")
    skipped.append("Whether the software has known faults. Look up the version on the maker's site.")
    order = list(LEVELS)
    return Report(sorted(found, key=lambda f: order.index(f.level)), checked, skipped)


def logins(device, has, add, checked, skipped):
    """Cisco IOS / IOS-XE: who can get in, and how."""
    running, state = device.running, device.system
    checked.append("Logins, remote access, the web page and spanning tree")
    setup = "First-time setup can create one." if looks_new(device) else "First-time setup, on the Device page, can create one."
    if not has(r"(?:username |enable (?:secret|password) |aaa new-model)"): add("login", "act", "The switch has no login", "Anyone with a console cable has full control of it.", setup)
    elif has(r"enable password ") and not has(r"enable secret "): add("enable", "improve", "The administrator password is stored weakly", "\"enable password\" can be read back from a copy of the configuration. \"enable secret\" cannot.", "Set an enable secret in Raw console. The switch then ignores the old one.")
    telnet = unsure = unlocked = False
    for body in re.findall(r"(?m)^line vty [^\n]*\n((?:[ \t][^\n]*\n?)*)", running):
        allowed = re.search(r"(?m)^\s+transport input (.+)$", body)
        if allowed and "none" in allowed[1]: continue
        telnet |= bool(allowed and re.search(r"\b(?:telnet|all)\b", allowed[1])); unsure |= not allowed
        unlocked |= bool(re.search(r"(?m)^\s+no login\s*$", body))
    if unlocked: add("open", "act", "Remote login without a password", "Anyone who can reach the switch over the network can log in.", "First-time setup, on the Device page, creates a login for remote access.")
    if telnet or unsure: add("telnet", "improve", "Telnet is allowed" if telnet else "Telnet may be allowed", "Telnet sends passwords unprotected over the network." + ("" if telnet else " The configuration does not say which kinds of remote login are allowed, and older software then accepts Telnet."), "First-time setup, on the Device page, switches remote login to SSH.")
    if re.search(r"(?m)^(?:enable password|username \S+(?: privilege \d+)? password|\s+password) (?!7 |encrypted)", running) and state.get("password_encryption") is False:
        add("plain", "improve", "Passwords are readable in the configuration", "Anyone who sees a copy or a backup can read them.", "The fix scrambles them, which only stops a casual look. Setting them again as a secret protects them properly.", system={"password_encryption": True})
    if state.get("smart_install") is False: add("vstack", "act", "Smart Install is on", "It lets anyone who can reach the switch replace its configuration without a password, and it is often attacked. It is only needed to set up new switches automatically from a central one.", "", system={"smart_install": True})
    if "smart_install" not in state: skipped.append("Smart Install, because the switch was not asked about it.")
    web = {k: True for k in ("http", "https") if state.get(k) is False}
    modern = re.match(r"(?:1[6-9]|2\d)\.", device.version)
    if "http" in web or web and modern:
        add("web", "act" if modern else "improve", "The switch's own web page is on", ("Serious faults in this page have been used to take over switches with this kind of software. " if modern else "Its login is sent without protection. ") + "Turn it off if you do not use it.", "Leave it on only if you or another program manage the switch in a web browser.", system=web if modern else {"http": True})
    if has(r"no spanning-tree vlan "): add("stp", "act", "Loop protection is off for some VLANs", "With spanning tree off, one wrong cable can bring down the whole network.", "In Raw console, enter spanning-tree vlan with the numbers that the configuration lists after \"no spanning-tree vlan\".")
    if not has(r"s?ntp (?:server|peer|pool)"): add("clock", "tidy", "The clock is not set over the network", "After a power cut the date can be wrong, and then the times in its log are of no use.", "Set a time server in Raw console, such as your router: ntp server 192.168.1.1")

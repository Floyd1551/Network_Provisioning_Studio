"""Small simulators for devices described by command libraries. Outputs are hand-written, not hardware captures."""
import re
from .vendor_demo import memory
from .model import vlan_set
from .vendors import get_driver
from .vendors.library import compact, spread, vlan_words


class PortExtras:
    """Power, speed and edge settings of the simulated ports. slots name what sets a line and what removes it."""
    slots, supply, cut = {}, "", ""

    def setting(self, port, command):
        """Carry out a port setting. Returns whether the command was one."""
        if command in (self.supply, self.cut): port["power"] = command == self.supply; return "power" in port
        for key, (sets, clears) in self.slots.items():
            if re.fullmatch(clears, command): port.setdefault("lines", {}).pop(key, None); return True
            if re.fullmatch(sets, command): port.setdefault("lines", {})[key] = command; return True
        return False

    def lines(self, port): return [" " + line for line in port.get("lines", {}).values()]


class ComwareDemo(PortExtras):
    slots = {"speed": (r"speed 10{1,3}", "speed auto"), "duplex": ("duplex (?:full|half)", "duplex auto"), "edge": ("stp edged-port", "undo stp edged-port")}
    supply, cut = "poe enable", "undo poe enable"
    simulated, prompt_style = True, "angle"
    bad = " % Unrecognized command found at '^' position."

    def __init__(self):
        self.sent, self.context, self.host = [], None, "LAB-5130"
        self.vlans = {1: "VLAN 0001", 10: "STAFF", 20: "VOICE"}
        self.ports = {f"GigabitEthernet1/0/{n}": dict(description="", shut=False, trunk=False, vlan=10, pvid=1, allowed={1}, up=n <= 2) for n in range(1, 25)}
        self.ports |= {f"Ten-GigabitEthernet1/0/{n}": dict(description="", shut=False, trunk=True, vlan=1, pvid=1, allowed={1, 10, 20}, up=n == 25) for n in range(25, 29)}
        self.ports["GigabitEthernet1/0/1"]["description"] = "Desk 1"
        for name, p in self.ports.items():
            if not name.startswith("Ten"): p["power"] = name.endswith("0/1")

    def connect(self): pass
    def close(self): pass

    def running(self):
        lines = ["#", " version 7.1.070, Release 3506P02", "#", f" sysname {self.host}", "#"]
        for number, name in sorted(self.vlans.items()): lines += [f"vlan {number}"] + ([f" name {name}"] if name != f"VLAN {number:04}" else []) + ["#"]
        for name, p in self.ports.items():
            lines += ["interface " + name, " port link-mode bridge"]
            if p["description"]: lines.append(" description " + p["description"])
            if p["trunk"]:
                lines.append(" port link-type trunk")
                if 1 not in p["allowed"]: lines.append(" undo port trunk permit vlan 1")
                lines += [" port trunk permit vlan " + words for words in vlan_words(compact(p["allowed"] - ({1} if len(p["allowed"]) < 4094 else set())))]
                if p["pvid"] != 1: lines.append(f" port trunk pvid vlan {p['pvid']}")
            elif p["vlan"] != 1: lines.append(f" port access vlan {p['vlan']}")
            if p["shut"]: lines.append(" shutdown")
            lines += self.lines(p) + ([" poe enable"] if p.get("power") else []) + ["#"]
        return "\n".join(lines + ["return"])

    def command(self, command):
        self.sent.append(command)
        if (kept := memory(self, get_driver(self.library), command, self.running)) is not None: return kept
        brief = lambda name: name.replace("Ten-GigabitEthernet", "XGE").replace("GigabitEthernet", "GE")
        if command == "display version": return "HPE Comware Software, Version 7.1.070, Release 3506P02\nCopyright (c) 2010-2020 Hewlett Packard Enterprise Development LP\nHPE 5130-24G-4SFP+ EI uptime is 2 weeks, 1 day, 3 hours, 5 minutes\nSimulated device"
        if command == "display current-configuration": return self.running()
        if command == "display vlan brief":
            return "Brief information about all VLANs:\nDefault VLAN ID: 1\nVLAN ID   Name                             Port\n" + "\n".join(f"{n:<9} {name:<32} GE1/0/1  GE1/0/2" for n, name in sorted(self.vlans.items()))
        if command == "display interface brief":
            rows = [f"{brief(n):<20} {'ADM' if p['shut'] else 'UP' if p['up'] else 'DOWN':<4} {'1G(a)' if p['up'] else 'auto':<7} {'F(a)' if p['up'] else 'A':<6} {'T' if p['trunk'] else 'A':<4} {p['pvid'] if p['trunk'] else p['vlan']:<4} {p['description']}" for n, p in self.ports.items()]
            return "Brief information on interfaces in route mode:\nInterface            Link Protocol Primary IP      Description\nVlan1                UP   UP       10.0.0.2\n\nBrief information on interfaces in bridge mode:\nInterface            Link Speed   Duplex Type PVID Description\n" + "\n".join(rows)
        if command == "display poe interface":
            return " Interface   PoE        Priority  CurPower  Oper    IEEE   Detection\n                                 (W)               Class  Status\n" + "\n".join(f" {brief(n):<11} {'Enabled' if p['power'] else 'Disabled':<10} Low       {'4.4' if p['power'] and p['up'] else '0.0'}       {'On' if p['power'] and p['up'] else 'Off'}     1      {'Delivering' if p['power'] else 'Disabled'}" for n, p in self.ports.items() if "power" in p) + "\n --- On State Ports: 1; Used: 4.4(W); Remaining: 365.6(W) ---"
        if command == "display lldp neighbor-information verbose":
            return ("LLDP neighbor-information of port 2[GigabitEthernet1/0/2]:\nLLDP agent nearest-bridge:\n LLDP neighbor index : 1\n Chassis type        : MAC address\n Chassis ID          : 70f9-6d6b-1234\n"
                    " Port ID type        : Interface name\n Port ID             : GigabitEthernet1/0/48\n System name         : DIST-01\n System description  : HPE Comware Platform Software\n Management address  : 10.0.0.1")
        if command == "display mac-address": return "MAC Address      VLAN ID    State            Port/Nickname            Aging\n00aa-bb00-0001   10         Learned          GE1/0/1                  Y"
        if command == "screen-length disable": return ""
        if command == "system-view" and self.context is None: self.context = "system"; return "System View: return to User View with Ctrl+Z."
        if self.context is None: return self.bad
        if command == "return": self.context = None; return ""
        if command == "quit": self.context = None if self.context == "system" else "system"; return ""
        if m := re.fullmatch(r"vlan (\d+)", command):
            self.context = int(m[1]); self.vlans.setdefault(int(m[1]), f"VLAN {int(m[1]):04}"); return ""
        if m := re.fullmatch(r"interface (\S+)", command):
            if m[1] not in self.ports: return self.bad
            self.context = m[1]; return ""
        if isinstance(self.context, int) and command.startswith("name "): self.vlans[self.context] = command[5:]; return ""
        p = self.ports.get(self.context)
        if p is None: return self.bad
        if command in ("shutdown", "undo shutdown"): p["shut"] = command == "shutdown"
        elif command.startswith("description "): p["description"] = command[12:]
        elif command == "undo description": p["description"] = ""
        elif command in ("port link-type access", "port link-type trunk"):
            trunk = command.endswith("trunk")
            if trunk != p["trunk"]: p.update(trunk=trunk, vlan=1, pvid=1, allowed={1})
        elif (m := re.fullmatch(r"port access vlan (\d+)", command)) and not p["trunk"] and int(m[1]) in self.vlans: p["vlan"] = int(m[1])
        elif (m := re.fullmatch(r"port trunk pvid vlan (\d+)", command)) and p["trunk"]: p["pvid"] = int(m[1])
        elif (m := re.fullmatch(r"undo port trunk permit vlan (.+)", command)) and p["trunk"]: p["allowed"] = p["allowed"] - spread(m[1])
        elif self.setting(p, command): pass
        elif (m := re.fullmatch(r"port trunk permit vlan (.+)", command)) and p["trunk"]: p["allowed"] = p["allowed"] | spread(m[1])
        else: return self.bad
        return ""


class WirelessDemo:
    simulated, prompt_style = True, "paren"

    def __init__(self):
        self.sent = []
        self.aps = {"AP-LOBBY": "a0:23:9f:00:00:01", "AP-WAREHOUSE": "a0:23:9f:00:00:02", "AP-OFFICE": "a0:23:9f:00:00:03"}
        self.wlans = {"1": ["Staff / Staff", "Enabled", "management"], "2": ["Guest Access / Guest", "Enabled", "guest"], "3": ["Scanners / WH-SCAN", "Disabled", "warehouse"]}

    def connect(self): pass
    def close(self): pass

    def command(self, command):
        self.sent.append(command)
        if command == "show sysinfo":
            return ("Manufacturer's Name.............................. Cisco Systems Inc.\nProduct Name..................................... Cisco Controller\nProduct Version.................................. 8.10.185.0\n"
                    "System Name...................................... LAB-WLC\nSystem Location..................................\nIP Address....................................... 10.0.0.5\nSystem Up Time................................... 12 days 3 hrs 4 mins 5 secs")
        if command == "show inventory": return 'NAME: "Chassis"    , DESCR: "Cisco 3500 Series Wireless LAN Controller"\nPID: AIR-CT3504-K9,  VID: V01,  SN: SIMULATED'
        if command == "show ap summary":
            return f"Number of APs.................................... {len(self.aps)}\n\nAP Name             Slots  AP Model              Ethernet MAC       Location          Country  IP Address       Clients\n------------------  -----  --------------------  -----------------  ----------------  -------  ---------------  -------\n" + \
                "\n".join(f"{n:<19} 2      AIR-AP2802I-B-K9      {mac}  default location  US       10.0.0.{50 + i}        {i * 4}" for i, (n, mac) in enumerate(self.aps.items()))
        if command == "show wlan summary":
            return f"Number of WLANs.................................. {len(self.wlans)}\n\nWLAN ID  WLAN Profile Name / SSID               Status    Interface Name\n-------  -------------------------------------  --------  --------------------\n" + \
                "\n".join(f"{i:<8} {n:<38} {s:<9} {f}" for i, (n, s, f) in self.wlans.items())
        if command == "show port summary":
            return ("           STP   Admin   Physical   Physical   Link   Link\nPr  Type   Stat   Mode     Mode      Status   Status  Trap     POE\n-- ------- ---- ------- ---------- ---------- ------ ------- ---------\n"
                    "1  Normal  Forw Enable  Auto       1000 Full  Up     Enable  N/A\n2  Normal  Disa Enable  Auto       Auto       Down   Enable  N/A\nRP Normal  Disa Enable  Auto       Auto       Down   Enable  N/A")
        if command == "config paging disable": return ""
        if (m := re.fullmatch(r"config wlan (enable|disable) (\d+)", command)) and m[2] in self.wlans: self.wlans[m[2]][1] = m[1].capitalize() + "d"; return ""
        if (m := re.fullmatch(r"config ap name (\S+) (\S+)", command)) and m[2] in self.aps: self.aps = {m[1] if n == m[2] else n: mac for n, mac in self.aps.items()}; return ""
        return "Incorrect usage.  Use the '?' or <TAB> key to list commands."


class PowerDemo:
    simulated, prompt_style = True, "apc"

    def __init__(self):
        self.sent, self.outlets = [], {str(n): [f"Outlet {n}", "On"] for n in range(1, 25)}
        for n, name in (("1", "Core switch"), ("2", "Firewall"), ("3", "File server"), ("8", "Test bench")): self.outlets[n][0] = name
        self.outlets["8"][1] = "Off"

    def connect(self): pass
    def close(self): pass

    def command(self, command):
        self.sent.append(command)
        ok = "E000: Success\n"
        if command == "prodInfo": return ok + "RPDU ID:        1*\nAOS 6.8.2\nSwitched Rack PDU 6.8.0\nModel:          AP8941\nName:           LAB-PDU\nLocation:       Rack 1\nContact:        Unknown\nPresent Outlets: 24\nSwitched Outlets: 24"
        if command == "about": return ok + "Hardware Factory\n---------------\nModel Number:       AP8941\nSerial Number:      SIMULATED1\nHardware Revision:  02"
        if command == "devReading power": return ok + "1.4 kW"
        if command == "phReading all current": return ok + "1: 6.2 A"
        if command == "olStatus all": return ok + "\n".join(f"{n:>2}: {name}: {state}" for n, (name, state) in self.outlets.items())
        if (m := re.fullmatch(r"(olOn|olOff|olReboot) (\d+)", command)) and m[2] in self.outlets:
            self.outlets[m[2]][1] = "Off" if m[1] == "olOff" else "On"
            return "E000: Success"
        return "E101: Command Not Found"


class SwitchDemo(PortExtras):
    """Shared state for the simulated switches below; each subclass speaks one brand's commands."""
    simulated, prompt_style, errors = True, "hash", "Invalid input"
    names = [str(n) for n in range(1, 29)]
    uplinks = ("25", "26", "27", "28")

    def __init__(self):
        self.sent, self.context = [], None
        self.vlans = {1: "DEFAULT_VLAN", 10: "STAFF", 20: "VOICE"}
        self.ports = {n: dict(description="", shut=False, up=i in (0, 1, 24), untagged=1 if n in self.uplinks else 10, tagged={10, 20} if n in self.uplinks else set()) for i, n in enumerate(self.names)}
        self.ports[self.names[0]]["description"] = "Desk 1"
        for n, p in self.ports.items():
            if n not in self.uplinks: p["power"] = True

    def connect(self): pass
    def close(self): pass

    def powered(self): return [(n, p, p["power"] and p["up"]) for n, p in self.ports.items() if "power" in p]

    def command(self, command):
        self.sent.append(command)
        if (kept := memory(self, get_driver(self.library), command, self.running)) is not None: return kept
        shown = self.show(command)
        if shown is not None: return shown
        if command in ("configure terminal", "system-view"): self.context = "config"; return ""
        if self.context is None: return self.errors
        if command in ("end", "return"): self.context = None; return ""
        if command in ("exit", "quit"): self.context = None if self.context == "config" else "config"; return ""
        return self.change(command) or ""

    def members(self, vlan, kind): return [n for n, p in self.ports.items() if (p["untagged"] == vlan if kind == "untagged" else vlan in p["tagged"])]


class ProCurveDemo(SwitchDemo):
    host = "LAB-2530"
    slots = {"speed": (r"speed-duplex 100?-(?:full|half)", "speed-duplex auto")}
    supply, cut = "power-over-ethernet", "no power-over-ethernet"

    def running(self):
        lines = ["Running configuration:", "", "; J9776A Configuration Editor; Created on release #YA.16.10.0014", "; Ver #14:41.6f.f8.1d.9b.3f.bf", f'hostname "{self.host}"', "trunk 27-28 trk1 lacp"]
        for n, p in self.ports.items():
            if p["description"] or p["shut"] or p.get("lines") or p.get("power") is False: lines += [f"interface {n}"] + self.lines(p) + (["   no power-over-ethernet"] if p.get("power") is False else []) + ([f'   name "{p["description"]}"'] if p["description"] else []) + (["   disable"] if p["shut"] else []) + ["   exit"]
        for v, name in sorted(self.vlans.items()):
            lines += [f"vlan {v}", f'   name "{name}"']
            for kind in ("untagged", "tagged"):
                names = [n for n in self.members(v, kind) if n not in ("27", "28")]
                if names: lines.append(f"   {kind} " + compact(int(n) for n in names) + (",Trk1" if self.members(v, kind)[-1] == "28" else ""))
            lines += ["   no ip address", "   exit"]
        lines += [f"spanning-tree {n} {word}" for n, p in self.ports.items() for word in sorted(p.get("stp", ()))]
        return "\n".join(lines)

    def show(self, command):
        if command == "show version": return "Image stamp:    /ws/swbuildm/YA_rel_code/build/lakes\n                Mar 10 2021 12:00:00\n                YA.16.10.0014\n                1125\nBoot Image:     Primary"
        if command == "show running-config": return self.running()
        if command in ("no page", "terminal width 511"): return ""
        if command == "show interfaces brief":
            return " Status and Counters - Port Status\n\n                          | Intrusion                           MDI  Flow Bcast\n  Port         Type       | Alert     Enabled Status Mode       Mode Ctrl Limit\n  ------------ ---------- + --------- ------- ------ ---------- ---- ---- -----\n" + "\n".join(
                f"  {n + ('-Trk1' if n in ('27', '28') else ''):<12} 100/1000T  | No        {'No ' if p['shut'] else 'Yes'}     {'Up  ' if p['up'] and not p['shut'] else 'Down'}   1000FDx    Auto off  0" for n, p in self.ports.items())
        if command == "show power-over-ethernet brief":
            return " Status and Counters - Port Power Status\n\n  PoE    | Power  Power    Alloc Alloc Actual Configured  Detection   Power\n  Port   | Enable Priority By    Power Power  Type        Status      Class\n  ------ + ------ -------- ----- ----- ------ ----------- ----------- -----\n" + "\n".join(f"  {n:<6} | {'Yes' if p['power'] else 'No':<6} low      usage 17 W  0.0 W              {'Delivering' if on else 'Searching' if p['power'] else 'Disabled'}   0" for n, p, on in self.powered())
        if command == "show lldp info remote-device":
            return " LLDP Remote Devices Information\n\n  LocalPort | ChassisId          PortId             PortDescr SysName\n  --------- + ------------------ ------------------ --------- ------------------\n  2         | bcf310-1f8b40      mgt0                         AP-LOBBY\n  25        | 3821c7-c1cd00      1                  1         DIST-01"
        if command == "show mac-address": return " Status and Counters - Port Address Table\n\n  MAC Address       Port                            VLAN\n  ----------------- ------------------------------- ----\n  00aabb-000001     1                               10\n  00aabb-000002     25                              20\n  00aabb-000003     Trk1                            20"

    def change(self, command):
        if (m := re.fullmatch(r"(no )?spanning-tree (\S+) (admin-edge-port|bpdu-protection)", command)) and m[2] in self.ports:
            words = self.ports[m[2]].setdefault("stp", set()); words.discard(m[3]) if m[1] else words.add(m[3]); return
        if m := re.fullmatch(r"interface (\S+)", command):
            if m[1] not in self.ports: return "Module not present for port or invalid port: " + m[1]
            self.context = ("port", m[1]); return
        if m := re.fullmatch(r"vlan (\d+)", command): self.vlans.setdefault(int(m[1]), "VLAN" + m[1]); self.context = ("vlan", int(m[1])); return
        kind, item = self.context if isinstance(self.context, tuple) else ("", "")
        if kind == "port":
            p = self.ports[item]
            if command in ("enable", "disable"): p["shut"] = command == "disable"
            elif command == "no name": p["description"] = ""
            elif m := re.fullmatch(r'name "(.*)"', command): p["description"] = m[1]
            elif self.setting(p, command): pass
            else: return "Invalid input: " + command
            return
        if kind == "vlan":
            if m := re.fullmatch(r'name "(.*)"', command): self.vlans[item] = m[1]; return
            m = re.fullmatch(r"(no )?(untagged|tagged) (\S+)", command)
            if m and m[3] in self.ports:
                p = self.ports[m[3]]
                if m[1]: p["tagged"] = p["tagged"] - {item}
                elif m[2] == "untagged": p["untagged"], p["tagged"] = item, p["tagged"] - {item}
                else: p["tagged"] = p["tagged"] | {item}; p["untagged"] = None if p["untagged"] == item else p["untagged"]
                return
        return "Invalid input: " + command


class FastIronDemo(SwitchDemo):
    host, errors = "LAB-ICX", "Invalid input -> command\nType ? for a list"
    slots = {"speed": (r"speed-duplex 100?-(?:full|half)", "speed-duplex auto"), "guard": ("stp-bpdu-guard", "no stp-bpdu-guard"), "edge": ("spanning-tree 802-1w admin-edge-port", "no spanning-tree 802-1w admin-edge-port")}
    supply, cut, release = "inline power", "no inline power", "08.0.90dT213"
    names = [f"1/1/{n}" for n in range(1, 25)] + [f"1/2/{n}" for n in range(1, 5)]
    uplinks = tuple(f"1/2/{n}" for n in range(1, 5))

    def running(self):
        lines = ["Current configuration:", "!", "ver " + self.release, "!", 'lag "core" dynamic id 1', " ports ethe 1/2/3 to 1/2/4", "!"]
        for v, name in sorted(self.vlans.items()):
            lines.append(f"vlan {v} name {name} by port")
            for kind in ("tagged", "untagged"):
                names = self.members(v, kind)
                if names and (v != 1): lines.append(f" {kind} " + " ".join("ethe " + n for n in names) + " ")
            lines.append("!")
        lines.append("hostname " + self.host)
        for n, p in self.ports.items():
            if p["description"] or p["shut"] or p.get("lines") or p.get("power") is False: lines += [f"interface ethernet {n}"] + self.lines(p) + ([" no inline power"] if p.get("power") is False else []) + ([" port-name " + p["description"]] if p["description"] else []) + ([" disable"] if p["shut"] else []) + ["!"]
        return "\n".join(lines + ["end"])

    def show(self, command):
        if command == "show version": return "  Copyright (c) Ruckus Networks, Inc. All rights reserved.\n    UNIT 1: compiled on Feb 19 2019 at 13:48:49 labeled as SPS08090\n        SW: Version " + self.release + "\n  HW: Stackable ICX7150-24-POE"
        if command == "show running-config": return self.running()
        if command == "skip-page-display": return ""
        if command == "show interfaces brief":
            return "Port       Link    State   Dupl Speed Trunk Tag Pvid Pri MAC             Name\n" + "\n".join(
                f"{n:<10} {'Disable None    None None ' if p['shut'] else 'Up      Forward Full 1G   ' if p['up'] else 'Down    None    None None '} None  {'Yes' if p['tagged'] else 'No '} {p['untagged']:<4} 0   d4c1.9e8f.1108  {p['description']}" for n, p in self.ports.items())
        if command == "show inline power":
            return "Power Capacity:         Total is 370000 mWatts. Current Free is 360500 mWatts.\n\nPort   Admin Oper   --Power(mWatts)--  PD Type   PD Class Pri Fault/\n       State State Consumed Allocated                          Error\n" + "\n".join(f"{n:<6} {'On ' if p['power'] else 'Off'}   {'On ' if on else 'Off'}   {'5070     9500      802.3af' if on else '   0        0      n/a    '}   n/a      3   n/a" for n, p, on in self.powered())
        if command == "show lldp neighbors detail":
            return 'Local port: 1/1/2\n  Neighbor: 0024.38a5.5f31, TTL 101 seconds\n    + Chassis ID (MAC address): 0024.38a5.5f00\n    + Port ID (MAC address): 0024.38a5.5f31\n    + System name         : "AP-LOBBY"\n    + Management address (IPv4): 10.0.0.9\n\nLocal port: 1/2/1\n  Neighbor: 001b.ed6b.3102, TTL 98 seconds\n    + Chassis ID (MAC address): 001b.ed6b.3100\n    + System name         : "DIST-01"'
        if command == "show mac-address": return "Total active entries from all ports = 2\nMAC-Address     Port                 Type         VLAN\n00aa.bb00.0001  1/1/1                Dynamic      10\n00aa.bb00.0002  lg1                  Dynamic      20"

    def change(self, command):
        if m := re.fullmatch(r"interface ethernet (\S+)", command):
            if m[1] not in self.ports: return "Error - invalid port"
            self.context = ("port", m[1]); return
        if m := re.fullmatch(r"vlan (\d+)(?: name (\S+) by port)?", command):
            self.vlans[int(m[1])] = m[2] or self.vlans.get(int(m[1]), "[None]"); self.context = ("vlan", int(m[1])); return
        kind, item = self.context if isinstance(self.context, tuple) else ("", "")
        if kind == "port":
            p = self.ports[item]
            if command in ("enable", "disable"): p["shut"] = command == "disable"
            elif command == "no port-name": p["description"] = ""
            elif command.startswith("port-name "): p["description"] = command[10:]
            elif self.setting(p, command): pass
            else: return self.errors
            return
        m = re.fullmatch(r"(no )?tagged ethernet (\S+)", command)
        if kind == "vlan" and m and m[2] in self.ports:
            p = self.ports[m[2]]
            if not m[1] and p["untagged"] == item: return f"Error - port ethe {m[2]} is an untagged member of vlan {item}"
            p["tagged"] = p["tagged"] - {item} if m[1] else p["tagged"] | {item}; return
        m = re.fullmatch(r"(no )?untagged ethernet (\S+)", command)
        if kind == "vlan" and m and m[2] in self.ports:
            p = self.ports[m[2]]
            if m[1]: p["untagged"] = 1; return
            if item in p["tagged"]: return f"Error - port ethe {m[2]} is a tagged member of vlan {item}"
            if p["untagged"] != 1: return f"Error - port ethe {m[2]} is not a member of the default vlan"
            p["untagged"] = item; return
        return self.errors


class HuaweiDemo(SwitchDemo):
    prompt_style, host, errors = "angle", "LAB-S5720", "Error: Unrecognized command found at '^' position."
    slots = {"speed": (r"speed 100?", "undo speed"), "duplex": ("duplex (?:full|half)", "undo duplex"), "edge": ("stp edged-port enable", "undo stp edged-port")}
    supply, cut = "poe enable", "undo poe enable"
    names = [f"GigabitEthernet0/0/{n}" for n in range(1, 25)] + [f"XGigabitEthernet0/0/{n}" for n in range(1, 5)]
    uplinks = tuple(f"XGigabitEthernet0/0/{n}" for n in range(1, 5))

    def __init__(self):
        super().__init__()
        self.vlans[1] = ""
        for n, p in self.ports.items(): p.update(type="trunk" if n in self.uplinks else "access", vlan=p.pop("untagged"), allowed={1} | p.pop("tagged"), pvid=1)
        self.ports["GigabitEthernet0/0/24"].update(type="", vlan=1)

    def running(self):
        lines = ["!Software Version V200R019C00SPC500", "#", "sysname " + self.host, "#", "vlan batch " + " ".join(str(v) for v in sorted(self.vlans) if v != 1), "#"]
        for v, name in sorted(self.vlans.items()):
            if name: lines += [f"vlan {v}", " description " + name]
        lines.append("#")
        for n, p in self.ports.items():
            lines.append("interface " + n)
            if p["description"]: lines.append(" description " + p["description"])
            if p["shut"]: lines.append(" shutdown")
            if p["type"]: lines.append(" port link-type " + p["type"])
            if p["type"] == "access" and p["vlan"] != 1: lines.append(f" port default vlan {p['vlan']}")
            if p["type"] == "trunk":
                if p["pvid"] != 1: lines.append(f" port trunk pvid vlan {p['pvid']}")
                if 1 not in p["allowed"]: lines.append(" undo port trunk allow-pass vlan 1")
                lines += [" port trunk allow-pass vlan " + w for w in vlan_words(compact(p["allowed"] - {1}))]
            if n == "XGigabitEthernet0/0/4": lines.append(" eth-trunk 1")
            lines += ([" undo negotiation auto"] if p.get("fixed") else []) + self.lines(p) + ([" undo poe enable"] if p.get("power") is False else [])
            lines.append("#")
        return "\n".join(lines + ["return"])

    def show(self, command):
        if command == "display version": return "Huawei Versatile Routing Platform Software\nVRP (R) software, Version 5.170 (S5720 V200R019C00SPC500)\nCopyright (C) 2000-2020 HUAWEI TECH Co., Ltd.\nHUAWEI S5720-28X-LI-AC Routing Switch uptime is 1 week, 2 days, 3 hours, 4 minutes"
        if command == "display current-configuration": return self.running()
        if command == "screen-length 0 temporary": return "Info: The configuration takes effect on the current user terminal interface only."
        if command == "display interface brief":
            return "PHY: Physical\n*down: administratively down\nInterface                   PHY   Protocol  InUti OutUti   inErrors  outErrors\n" + "\n".join(
                f"{n:<27} {'*down' if p['shut'] else 'up' if p['up'] else 'down':<5} {'up' if p['up'] else 'down':<9}    0%     0%          0          0" for n, p in self.ports.items()) + "\nVlanif1                     up    up           --     --          0          0"
        if command == "display poe power-state":
            return "PORTNAME              POWERON/OFF  ENABLED  FAST-ON  PRIORITY  STATUS\n--------------------------------------------------------------------\n" + "\n".join(f"{n:<22}{'on' if on else 'off':<13}{'enable' if p['power'] else 'disable':<9}disable  Low       {'Powered' if on else 'Detecting' if p['power'] else 'Disabled'}" for n, p, on in self.powered())
        if command == "display lldp neighbor": return "GigabitEthernet0/0/1 has 0 neighbors\n\nGigabitEthernet0/0/2 has 1 neighbors:\n\nNeighbor index : 1\nChassis type :macAddress\nChassis ID :f55f-c2c5-e180\nPort ID type :interfaceName\nPort ID :Gi1/0/1\nSystem name :AP-LOBBY\nSystem description :Wireless access point\nManagement address : 10.0.0.9"
        if command == "display mac-address": return "MAC Address    VLAN/VSI/BD                       Learned-From        Type\n-------------------------------------------------------------------------------\n00aa-bb00-0001 10/-/-                            GE0/0/1             dynamic"

    def change(self, command):
        if m := re.fullmatch(r"interface (\S+)", command):
            if m[1] not in self.ports: return "Error: Wrong parameter found at '^' position."
            self.context = ("port", m[1]); return
        if m := re.fullmatch(r"vlan (\d+)", command): self.vlans.setdefault(int(m[1]), ""); self.context = ("vlan", int(m[1])); return
        kind, item = self.context if isinstance(self.context, tuple) else ("", "")
        if kind == "vlan" and command.startswith("description "): self.vlans[item] = command[12:]; return
        if kind != "port": return self.errors
        p = self.ports[item]
        if command in ("shutdown", "undo shutdown"): p["shut"] = command == "shutdown"
        elif command == "undo description": p["description"] = ""
        elif command.startswith("description "): p["description"] = command[12:]
        elif command == "undo negotiation auto": p["fixed"] = True
        elif command == "negotiation auto": p["fixed"] = False; p.get("lines", {}).pop("speed", 0); p.get("lines", {}).pop("duplex", 0)
        elif re.match("(?:speed|duplex) ", command) and not p.get("fixed"): return "Error: The interface is in auto-negotiation mode."
        elif self.setting(p, command): pass
        elif m := re.fullmatch(r"port link-type (access|trunk)", command):
            if m[1] != p["type"] and (p["vlan"], p["pvid"], p["allowed"]) != (1, 1, {1}): return "Error: Please renew the default configurations."
            p["type"] = m[1]
        elif p["type"] == "access" and command == "undo port default vlan": p["vlan"] = 1
        elif p["type"] == "access" and (m := re.fullmatch(r"port default vlan (\d+)", command)): p["vlan"] = int(m[1])
        elif p["type"] == "trunk" and command == "undo port trunk pvid vlan": p["pvid"] = 1
        elif p["type"] == "trunk" and (m := re.fullmatch(r"port trunk pvid vlan (\d+)", command)): p["pvid"] = int(m[1])
        elif p["type"] == "trunk" and (m := re.fullmatch(r"undo port trunk allow-pass vlan (.+)", command)): p["allowed"] = p["allowed"] - spread(m[1])
        elif p["type"] == "trunk" and (m := re.fullmatch(r"port trunk allow-pass vlan (.+)", command)): p["allowed"] = p["allowed"] | spread(m[1])
        else: return self.errors


class SmallBusinessDemo(SwitchDemo):
    host, errors, release = "LAB-SG350", "% Unrecognized command", "2.5.0.83"
    slots = {"speed": (r"speed 100?", "no speed"), "duplex": ("duplex (?:full|half)", "no duplex"), "guard": ("spanning-tree bpduguard (?:enable|disable)", "no spanning-tree bpduguard"), "edge": ("spanning-tree portfast", "no spanning-tree portfast")}
    supply, cut = "power inline auto", "power inline never"
    names = [f"gi{n}" for n in range(1, 29)]
    uplinks = ("gi25", "gi26", "gi27", "gi28")

    def __init__(self):
        super().__init__()
        self.vlans[1] = ""
        for n, p in self.ports.items(): p["mode"] = "trunk" if n in self.uplinks else "access"
        self.ports["gi24"].update(mode="", untagged=1)
        for n, p in self.ports.items(): p.update(native=1, allowed=({10, 20} if n in self.uplinks else set()) if self.release.startswith("1") else {1, 10, 20} if n in self.uplinks else vlan_set("all"))

    def running(self):
        lines = ["config-file-header", self.host, f"v{self.release} / RTESLA2.5_930_181_045", "CLI v1.0", "!", "vlan database", "vlan " + ",".join(str(v) for v in sorted(self.vlans) if v != 1), "exit", "hostname " + self.host, "!"]
        for v, name in sorted(self.vlans.items()):
            if name: lines += [f"interface vlan {v}", " name " + name, "!"]
        for n, p in self.ports.items():
            body = ([f' description "{p["description"]}"'] if p["description"] else []) + ([" shutdown"] if p["shut"] else []) + ([" switchport mode " + p["mode"]] if p["mode"] else [])
            if p["mode"] == "access" and p["untagged"] != 1: body.append(f" switchport access vlan {p['untagged']}")
            if p["native"] != 1: body.append(f" switchport trunk native vlan {p['native']}")
            if self.release.startswith("1") and p["allowed"]: body.append(" switchport trunk allowed vlan add " + compact(p["allowed"]))
            if not self.release.startswith("1") and len(p["allowed"]) < 4094: body.append(" switchport trunk allowed vlan remove " + compact(vlan_set("all") - p["allowed"]))
            body += ([" no negotiation"] if p.get("fixed") else []) + self.lines(p) + ([" power inline never"] if p.get("power") is False else [])
            if n == "gi28": body.append(" channel-group 1 mode auto")
            if body: lines += ["interface GigabitEthernet" + n[2:]] + body + ["!"]
        return "\n".join(lines + ["exit"])

    def show(self, command):
        if command == "show system": return f"System Description:                       SG350-28 28-Port Gigabit Managed Switch\nSystem Up Time (days,hour:min:sec):       70,03:16:47\nSystem Name:                              {self.host}\nSystem Object ID:                         1.3.6.1.4.1.9.6.1.95.28.5"
        if command == "show version": return "Active-image: flash://system/images/image1.bin\n  Version: " + self.release + "\nInactive-image: flash://system/images/_image1.bin\n  Version: 2.4.0.94"
        if command == "show running-config": return self.running()
        if command in ("terminal datadump", "terminal width 0"): return ""
        if command == "show interfaces status":
            return "                                             Flow Link          Back   Mdix\nPort     Type         Duplex  Speed Neg      ctrl State       Pressure Mode\n-------- ------------ ------  ----- -------- ---- ----------- -------- -------\n" + "\n".join(
                f"{n:<8} 1G-Copper    Full    1000  Enabled  Off  Up          Disabled Off" if p["up"] and not p["shut"] else f"{n:<8} 1G-Copper      --      --     --     --  Down           --     --" for n, p in self.ports.items())
        if command == "show power inline":
            return "Interface Admin  Oper       Power       Class   Device                 Priority\n--------- ------ ---------- ----------- ------- ---------------------- --------\n" + "\n".join(f"{n:<9} {'Auto ' if p['power'] else 'Never'}  {'On' if on else 'Searching' if p['power'] else 'Off':<10} {'12.0 (25.800)' if on else '0.0'}  4                              low" for n, p, on in self.powered())
        if command == "show lldp neighbors": return "System capability legend:\nB - Bridge; R - Router\n\n  Port        Device ID        Port ID       System Name    Capabilities  TTL\n--------- ----------------- ------------- ----------------- ------------ -----\ngi2       28:6f:7f:0b:75:a0      Gi0      Fjallarodgardsfor      B        105\n                                          skola-AP03"
        if command == "show mac address-table": return "Flags: I - Internal usage VLAN\nAging time is 300 sec\n\n    Vlan          Mac Address         Port       Type\n------------ --------------------- ---------- ----------\n     1         00:08:32:0f:00:61       0         self\n     10        00:aa:bb:00:00:01      gi1      dynamic\n     20        00:aa:bb:00:00:02      Po1      dynamic"

    def change(self, command):
        if command == "vlan database": self.context = ("database", 0); return
        if m := re.fullmatch(r"interface vlan (\d+)", command): self.context = ("vlan", int(m[1])); return
        if m := re.fullmatch(r"interface (\S+)", command):
            if m[1] not in self.ports: return "% bad parameter value"
            self.context = ("port", m[1]); return
        kind, item = self.context if isinstance(self.context, tuple) else ("", "")
        if kind == "database" and (m := re.fullmatch(r"vlan (\d+)", command)): self.vlans.setdefault(int(m[1]), ""); return
        if kind == "vlan" and item in self.vlans and command.startswith("name "): self.vlans[item] = command[5:]; return
        if kind != "port": return self.errors
        p = self.ports[item]
        if command in ("shutdown", "no shutdown"): p["shut"] = command == "shutdown"
        elif command == "no description": p["description"] = ""
        elif m := re.fullmatch(r'description "(.*)"', command): p["description"] = m[1]
        elif command == "switchport mode access": p["mode"] = "access"
        elif m := re.fullmatch(r"switchport access vlan (\d+)", command): p["untagged"] = int(m[1])
        elif command == "switchport mode trunk": p["mode"] = "trunk"
        elif m := re.fullmatch(r"switchport trunk native vlan (\d+)", command): p["native"] = int(m[1])
        elif m := re.fullmatch(r"switchport trunk allowed vlan (add|remove) (\S+)", command): p["allowed"] = p["allowed"] | vlan_set(m[2]) if m[1] == "add" else p["allowed"] - vlan_set(m[2])
        elif command in ("negotiation", "no negotiation"): p["fixed"] = command != "negotiation"
        elif self.setting(p, command): pass
        else: return self.errors


class PlanetDemo(SwitchDemo):
    """Shaped like a capture from a GS-5220-16S8C."""
    host, errors = "LAB-PLANET", "          ^\n% Invalid word detected at '^' marker."
    slots = {"speed": (r"speed 10{1,3}", "speed auto"), "duplex": ("duplex (?:full|half)", "duplex auto"), "guard": ("spanning-tree bpdu-guard", "no spanning-tree bpdu-guard"), "edge": ("spanning-tree edge", "no spanning-tree edge")}
    names = [f"GigabitEthernet 1/{n}" for n in range(1, 25)]
    uplinks = tuple(f"GigabitEthernet 1/{n}" for n in range(21, 25))

    def __init__(self):
        super().__init__()
        self.vlans[1] = "default"
        for n, p in self.ports.items(): p.pop("power", None); p.update(up=n in (self.names[0], self.names[1], self.uplinks[0]), mode="trunk" if n in self.uplinks else "access", native=1, allowed={1, 10, 20} if n in self.uplinks else vlan_set("all"))

    def running(self):
        lines = ["hostname " + self.host, "username admin privilege 15 password encrypted U0lNVUxBVEVE", "!"]
        for v, name in sorted(self.vlans.items()): lines += [f"vlan {v}"] + ([" name " + name] if v != 1 else []) + ["!"]
        lines += ["spanning-tree mode rstp", "voice vlan oui 00-03-6B description Cisco phones", "!"]
        for i, (n, p) in enumerate(self.ports.items()):
            lines += ["interface " + n] + ([f" switchport access vlan {p['untagged']}"] if p["mode"] == "access" and p["untagged"] != 1 else []) + ([f" switchport trunk native vlan {p['native']}"] if p["native"] != 1 else [])
            if len(p["allowed"]) < 4094: lines.append(" switchport trunk allowed vlan " + compact(p["allowed"]) + (",4095" if 4094 in p["allowed"] else ""))
            lines += ([" switchport mode trunk"] if p["mode"] == "trunk" else []) + ([" shutdown"] if p["shut"] else []) + self.lines(p) + [" lldp cdp-aware  "] + ([" media-type rj45"] if i < 8 else [])
            lines += ([" description " + p["description"]] if p["description"] else []) + ([" aggregation group 1"] if n == self.names[-1] else []) + ["!"]
        return "\n".join(["Building configuration..."] + lines + ["interface vlan 1", " ip address 192.0.2.4 255.255.255.0", "!", "spanning-tree aggregation", " spanning-tree link-type point-to-point", "!", "line console 0", "!", "end"])

    def show(self, command):
        if command == "show version": return ("\nMAC Address      : 00-30-4f-00-00-01\nSystem Contact   : \nSystem Name      : " + self.host + "\nSystem Uptime    : 16:34:00\n\nActive Image\n------------\nImage            :  (primary)\n"
            "Version          : 1.366180531\n\nAlternate Image\n---------------\nVersion          : 1.342c160707\n\nProduct          : PLANETGS-5220-16S8C Managed Switch\nSoftware Version : 1.366180531\nBuild Date       : 2018-05-31T10:42:51+08:00\n")
        if command == "show running-config": return self.running()
        if command in ("terminal length 0", "terminal width 0"): return ""
        if command == "show interface * status":
            return "Interface              Mode     Speed & Duplex  Flow Control  Max Frame  Excessive  Link      \n----------------------  -------  --------------  ------------  ---------  ---------  --------  \n" + "\n".join(
                f"{n:<22}  {'disabled' if p['shut'] else 'enabled '} Auto            disabled      10056      Discard    {'1Gfdx' if p['up'] and not p['shut'] else 'Down'}       " for n, p in self.ports.items())
        if command == "show vlan": return "VLAN  Name                              Interfaces\n----  --------------------------------  ----------\n" + "\n".join(f"{v:<5} {name:<33} Gi 1/1-24" for v, name in sorted(self.vlans.items()))
        if command == "show lldp neighbors": return "Local Interface    : GigabitEthernet 1/2\nChassis ID         : 00-24-38-A5-5F-00\nPort ID            : eth0\nPort Description   : \nSystem Name        : AP-LOBBY\nSystem Capabilities : Bridge(+), WLAN Access Point(+)\nManagement Address : 192.0.2.10 (IPv4)\n"
        if command == "show mac address-table": return "Type    VID  MAC Address        Ports\nStatic  1    01:00:0c:cc:cc:cc   CPU\nDynamic 10   00:aa:bb:00:00:01   GigabitEthernet 1/1\nDynamic 1    00:aa:bb:00:00:02   GigabitEthernet 1/21"

    def change(self, command):
        if m := re.fullmatch(r"interface (.+)", command):
            if m[1] not in self.ports: return self.errors
            self.context = ("port", m[1]); return
        if m := re.fullmatch(r"vlan (\d+)", command): self.vlans.setdefault(int(m[1]), f"VLAN{int(m[1]):04}"); self.context = ("vlan", int(m[1])); return
        kind, item = self.context if isinstance(self.context, tuple) else ("", "")
        if kind == "vlan" and (m := re.fullmatch(r"name (\S+)", command)): self.vlans[item] = m[1]; return
        if kind != "port": return self.errors
        p = self.ports[item]
        if command in ("shutdown", "no shutdown"): p["shut"] = command == "shutdown"
        elif command == "no description": p["description"] = ""
        elif m := re.fullmatch(r"description (.+)", command): p["description"] = m[1]
        elif m := re.fullmatch(r"switchport mode (access|trunk)", command): p["mode"] = m[1]
        elif m := re.fullmatch(r"switchport access vlan (\d+)", command): p["untagged"] = int(m[1])
        elif m := re.fullmatch(r"switchport trunk native vlan (\d+)", command): p["native"] = int(m[1])
        elif m := re.fullmatch(r"switchport trunk allowed vlan (add|remove) (\S+)", command): p["allowed"] = p["allowed"] | vlan_set(m[2]) if m[1] == "add" else p["allowed"] - vlan_set(m[2])
        elif self.setting(p, command): pass
        else: return self.errors


class UpsDemo:
    simulated, prompt_style = True, "apc"

    def __init__(self): self.sent, self.name, self.location, self.tested = [], "LAB-UPS", "Rack 1", False
    def connect(self): pass
    def close(self): pass

    def command(self, command):
        self.sent.append(command)
        ok = "E000: Success\n"
        if command == "detstatus -all":
            return ok + ("Status of UPS: Online - Green Mode\nLast Transfer: None\nInput Status: Acceptable\nNext Battery Replacement Date: 04/03/2027\nRuntime Remaining: 1 hr 26 min 0 sec\nBattery State Of Charge: 100.0 %\n"
                         "Output Voltage: 122.4 VAC\nOutput Frequency: 60.0 Hz\nOutput Watts Percent: 20.1 %\nOutput VA Percent: 16.2 %\nOutput Current: 1.91 A\nInput Voltage: 122.4 VAC\nInput Frequency: 60.0 Hz\n"
                         "Battery Voltage: 27.0 VDC\nBattery Temperature: 30.6 C, 87.0 F\nSelf-Test Result: Passed via management device\nSelf-Test Date: 11/01/2026")
        if command == "upsabout": return ok + "Model: Smart-UPS 1500\nSKU: SMT1500\nSerial Number: SIMULATED1\nFirmware Revision: UPS 09.3 (ID18)\nManufacture Date: 07/27/2024\nApparent Power Rating: 1440 VA\nReal Power Rating: 1000 W\nBattery SKU: RBC7"
        if command == "system": return ok + f"Name: {self.name}\nLocation: {self.location}\nContact: Unknown"
        if m := re.fullmatch(r'system -(n|l) "(.+)"', command): setattr(self, "name" if m[1] == "n" else "location", m[2]); return "E000: Success"
        if command == "ups -s start": self.tested = True; return "E000: Success"
        return "E101: Command Not Found"


class CyberPowerDemo:
    simulated, prompt_style = True, "cyberpower"

    def __init__(self): self.sent, self.name, self.location, self.tested = [], "LAB-CYBER", "Server-Room", False
    def connect(self): pass
    def close(self): pass

    def command(self, command):
        self.sent.append(command)
        if command == "ups info show": return "UPS information\n      Model: OL1000XL\n      Voltage Rating: 100V\n      Working Frequency: 40~70 Hz\n      Power Rating: 1000 VA\n      Load Power: 900 Watts\n      Next Battery Replacement Date:\n      Extended Battery Pack: 4"
        if command == "ups input show": return "Input information\n      Status: Normal\n      Voltage: 119.5 V"
        if command == "ups output show": return "Output information\n      Status: Normal\n      Load: 23 %"
        if command == "upsbatt show": return "Battery information\n      Status: Normal\n      Remaining Capacity: 100 %\n      Remaining Runtime: 48 min"
        if command == "sys show": return f"      Name: {self.name}\n      Location: {self.location}\n      Contact: Administrator\n      Model: RMCARD205 (305)\n      Hardware Version: 1.1\n      Firmware Version: 1.0.3"
        if m := re.fullmatch(r"sys (name|location) (\S+)", command): setattr(self, m[1], m[2]); return ""
        if command == "upsbatt test": self.tested = True; return ""
        return "      ^\nCommand not found"


class OpengearDemo:
    simulated, prompt_style = True, "shell"

    def __init__(self):
        self.sent, self.applied = [], 0
        self.ports = {n: dict(charsize="8", flowcontrol="None", label=f"Port {n}", mode="portmanager", parity="None", pinout="X2", speed="9600", stop="1") for n in range(1, 17)}
        for n, name in ((1, "Core switch"), (2, "Firewall"), (3, "Router")): self.ports[n]["label"] = name
        self.ports[2]["speed"] = "115200"; self.ports[3]["password"] = "hunter2"

    def connect(self): pass
    def close(self): pass

    def command(self, command):
        self.sent.append(command)
        if command == "config -g config.ports": return "\n".join(f"config.ports.port{n}.{k} {v}" for n in sorted(self.ports, key=str) for k, v in sorted(self.ports[n].items()))
        if command == "config -g config.system.name": return "config.system.name LAB-CONSOLE"
        if command == "cat /etc/version": return "OpenGear/IM72xx Version 4.13.1 0b1a2c3d -- Tue Jan 1 00:00:00 UTC 2024"
        if m := re.fullmatch(r'config -s config\.ports\.port(\d+)\.(\w+)=("?)([^"]+)\3', command): self.ports[int(m[1])][m[2]] = m[4]; return ""
        if command == "config -r serialconfig": self.applied += 1; return "- Configurator 'serialconfig' ran in 0 seconds."
        return f"-bash: {command.split()[0]}: command not found"


class LantronixDemo:
    simulated, prompt_style, host = True, "bracket", "LAB-SLC"

    def __init__(self):
        self.sent = []
        self.ports = {n: dict(name=f"Port-{n}", baud="9600", databits="8", parity="none", stopbits="1", flowcontrol="xon/xoff") for n in range(1, 17)}
        self.ports[1]["name"], self.ports[7]["name"] = "Core-switch", "SLC -251"

    def connect(self): pass
    def close(self): pass

    def command(self, command):
        self.sent.append(command)
        if command == "show deviceport names":
            return "___Current Device Port Names___________________________________________________\n" + "\n".join(f"{n:02} - {self.ports[n]['name']:<30} {n + 8:02} - {self.ports[n + 8]['name']}" for n in range(1, 9))
        if command == "show network port 1 host": return f"___Current Hostname Settings___________________________________________________\nHostname: {self.host}\nDomain: <none>"
        if command == "admin version": return "Model Number: SLC 16\nFirmware Version: 7.5"
        if (m := re.fullmatch(r"show deviceport port (\d+)", command)) and int(m[1]) in self.ports:
            p = self.ports[int(m[1])]
            return (f"___Current Device Port Settings________________________________________________\nNumber: {m[1]} Name: {p['name']}\nModem Settings-------------------Data Settings----------IP Settings---------\n"
                    f"Modem State: disabled             Baud Rate: {p['baud']:<13}Telnet: disabled\nModem Mode: text                  Data Bits: {p['databits']:<13}Telnet Port: 20{int(m[1]):02}\nTimeout Logins: disabled          Stop Bits: {p['stopbits']:<13}SSH: enabled\n"
                    f"Local IP: negotiate               Parity: {p['parity']:<16}SSH Port: 30{int(m[1]):02}\nRemote IP: negotiate              Flow Control: {p['flowcontrol']} IP: <none>\nAuthentication: PAP               Logins: disabled\n"
                    + "\n".join(f"Dial-out setting {i}: <none>" for i in range(24)) + "\nMax size of files: 2048")
        if (m := re.fullmatch(r"set deviceport port (\d+) (\w+) (\S+)", command)) and int(m[1]) in self.ports and m[2] in self.ports[1]:
            self.ports[int(m[1])][m[2]] = m[3]; return "Device Port settings successfully updated."
        return "Invalid command"


DEMOS = {"hpe_comware": ComwareDemo, "cisco_aireos": WirelessDemo, "apc_rpdu": PowerDemo, "apc_ups": UpsDemo, "cyberpower_ups": CyberPowerDemo, "opengear": OpengearDemo, "lantronix_slc": LantronixDemo, "hp_procurve": ProCurveDemo, "ruckus_fastiron": FastIronDemo,
         "huawei_vrp": HuaweiDemo, "cisco_smb": SmallBusinessDemo, "planet_gs5220": PlanetDemo}
for _ident, _demo in DEMOS.items(): _demo.library = _ident

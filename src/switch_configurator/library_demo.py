"""Small simulators for devices described by command libraries. Outputs are hand-written, not hardware captures."""
import re
from .vendors.library import compact, spread, vlan_words


class ComwareDemo:
    simulated, prompt_style = True, "angle"
    bad = " % Unrecognized command found at '^' position."

    def __init__(self):
        self.sent, self.context, self.host = [], None, "LAB-5130"
        self.vlans = {1: "VLAN 0001", 10: "STAFF", 20: "VOICE"}
        self.ports = {f"GigabitEthernet1/0/{n}": dict(description="", shut=False, trunk=False, vlan=10, pvid=1, allowed={1}, up=n <= 2) for n in range(1, 25)}
        self.ports |= {f"Ten-GigabitEthernet1/0/{n}": dict(description="", shut=False, trunk=True, vlan=1, pvid=1, allowed={1, 10, 20}, up=n == 25) for n in range(25, 29)}
        self.ports["GigabitEthernet1/0/1"]["description"] = "Desk 1"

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
            lines.append("#")
        return "\n".join(lines + ["return"])

    def command(self, command):
        self.sent.append(command)
        brief = lambda name: name.replace("Ten-GigabitEthernet", "XGE").replace("GigabitEthernet", "GE")
        if command == "display version": return "HPE Comware Software, Version 7.1.070, Release 3506P02\nCopyright (c) 2010-2020 Hewlett Packard Enterprise Development LP\nHPE 5130-24G-4SFP+ EI uptime is 2 weeks, 1 day, 3 hours, 5 minutes\nSimulated device"
        if command == "display current-configuration": return self.running()
        if command == "display vlan brief":
            return "Brief information about all VLANs:\nDefault VLAN ID: 1\nVLAN ID   Name                             Port\n" + "\n".join(f"{n:<9} {name:<32} GE1/0/1  GE1/0/2" for n, name in sorted(self.vlans.items()))
        if command == "display interface brief":
            rows = [f"{brief(n):<20} {'ADM' if p['shut'] else 'UP' if p['up'] else 'DOWN':<4} {'1G(a)' if p['up'] else 'auto':<7} {'F(a)' if p['up'] else 'A':<6} {'T' if p['trunk'] else 'A':<4} {p['pvid'] if p['trunk'] else p['vlan']:<4} {p['description']}" for n, p in self.ports.items()]
            return "Brief information on interfaces in route mode:\nInterface            Link Protocol Primary IP      Description\nVlan1                UP   UP       10.0.0.2\n\nBrief information on interfaces in bridge mode:\nInterface            Link Speed   Duplex Type PVID Description\n" + "\n".join(rows)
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


DEMOS = {"hpe_comware": ComwareDemo, "cisco_aireos": WirelessDemo, "apc_rpdu": PowerDemo}

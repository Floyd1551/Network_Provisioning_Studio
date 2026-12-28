"""A two-member WS-C3750X-48P stack with 10G modules, as plain show output. Synthetic, not a recording."""


class Stack:
    simulated = True

    def __init__(self, units=2):
        self.names, self.hook = [], None
        for u in range(1, units + 1):
            self.names += [f"GigabitEthernet{u}/0/{n}" for n in range(1, 49)] + [f"GigabitEthernet{u}/1/{n}" for n in range(1, 5)] + [f"TenGigabitEthernet{u}/1/{n}" for n in range(1, 3)]

    def connect(self): pass
    def close(self): pass

    def state(self, i, name):
        if "/1/" in name: return ("connected", "trunk") if name.startswith("Ten") and name.endswith("/1") else ("notconnect", "1")
        return ("disabled" if i % 17 == 5 else "err-disabled" if i == 30 else "connected" if i % 3 else "notconnect"), str((10, 20, 110)[i // 8 % 3])

    def command(self, command):
        if self.hook: self.hook(command)
        states = {n: self.state(i, n) for i, n in enumerate(self.names)}
        abbreviate = lambda n: n.replace("TenGigabitEthernet", "Te").replace("GigabitEthernet", "Gi")
        if command == "show version": return "Cisco IOS Software, C3750E Software (C3750E-UNIVERSALK9-M), Version 15.2(4)E10, RELEASE SOFTWARE\nModel number                    : WS-C3750X-48P-S"
        if command == "show running-config":
            lines = ["version 15.2", "hostname LAB-3750X", "!"]
            for n, (status, vlan) in states.items():
                lines += ["interface " + n] + ([" switchport mode trunk", " channel-group 1 mode active"] if vlan == "trunk" else [f" switchport access vlan {vlan}", " switchport mode access"]) + ([" shutdown"] if status == "disabled" else []) + ["!"]
            return "\n".join(lines + ["end"])
        if command == "show interfaces status":
            return "\n".join(f"{abbreviate(n):10}                    {s:12} {v:10} a-full a-1000 10/100/1000BaseTX" for n, (s, v) in states.items())
        if command == "show vlan brief": return "1    default    active\n10   STAFF    active\n20   VOICE    active\n110  CAMERAS    active"
        if command == "show cdp neighbors detail":
            return "\n-------------------------\n".join(f"Device ID: {d}\n  IP address: {ip}\nPlatform: {p},  Capabilities: Host\nInterface: {i},  Port ID (outgoing port): {r}" for d, ip, p, i, r in (
                ("CORE-01.lab.example", "10.0.0.1", "cisco WS-C4500X-32", "TenGigabitEthernet1/1/1", "TenGigabitEthernet1/1/9"),
                ("CORE-01.lab.example", "10.0.0.1", "cisco WS-C4500X-32", "TenGigabitEthernet2/1/1", "TenGigabitEthernet2/1/9"),
                ("SEP001122334455", "10.0.20.11", "Cisco IP Phone 8841", "GigabitEthernet1/0/2", "Port 1"),
                ("AP-LOBBY", "10.0.10.9", "cisco AIR-AP2802I-B-K9", "GigabitEthernet1/0/3", "GigabitEthernet0")))
        if command.startswith("show lldp"): return "% LLDP is not enabled"
        if command == "show mac address-table":
            return "\n".join([" All    0100.0ccc.cccc    STATIC      CPU"] + [f"  {v}    00aa.bb00.{i:04x}    DYNAMIC     {abbreviate(n)}" for i, (n, (s, v)) in enumerate(states.items()) if s == "connected" and v != "trunk"]
                             + [f"  10    00cc.dd00.{i:04x}    DYNAMIC     Po1" for i in range(60)])
        if command.startswith("terminal"): return ""
        return "% Invalid input detected at '^' marker."

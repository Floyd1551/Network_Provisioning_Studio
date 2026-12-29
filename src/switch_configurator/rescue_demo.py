"""A simulated Catalyst with an unknown password, seen through its console cable. It follows the order in Cisco's guide."""
from .transport import DemoTransport


class LockedSwitch:
    is_open = True

    def __init__(self, recovery=True, aaa=False, missed=False):
        """recovery False: the owner turned password recovery off. missed: the button is let go too early the first time."""
        self.recovery, self.aaa = recovery, aaa
        self.old = DemoTransport(); self.old.host = "OLD-CORE"
        text = self.old.running().replace("\nhostname", ("\naaa new-model" if aaa else "") + "\nhostname").replace("line con 0", "interface Vlan10\n ip address 10.0.10.2 255.255.255.0\n!\nline con 0\n password forgotten-9\n login")
        self.files = {"c3750e-universalk9-mz.bin": "", "config.text": text, "vlan.dat": "", "private-config.text": ""}
        self.demo, self.state, self.queue, self.sent, self.line = None, "off", [], [], b""
        self.power = [b"\r\nPress RETURN to get started!\r\n", b""] * missed + [self.interrupted()]

    def interrupted(self):
        if not self.recovery: return b"\r\nThe password-recovery mechanism has been triggered, but\r\nis currently disabled.  Access to the boot loader prompt\r\nthrough the password-recovery mechanism is disallowed at\r\nthis point.\r\n\r\nWould you like to reset the system back to the default configuration (y/n)?"
        return b"\r\nThe system has been interrupted prior to initializing the\r\nflash file system.\r\n\r\n    flash_init\r\n    load_helper\r\n    boot\r\n\r\nswitch: "

    @property
    def in_waiting(self): return len(self.queue[0]) if self.queue else 0

    def read(self, count):
        if self.queue: return self.queue.pop(0)
        if self.state == "off" and self.power:
            data = self.power.pop(0)
            if not self.power: self.state = "loader" if self.recovery else "asking"
            return data
        return b""

    def reset_input_buffer(self): self.queue.clear()
    def close(self): self.is_open = False

    def write(self, data):
        self.line += data
        while b"\r" in self.line:
            line, self.line = self.line.split(b"\r", 1); line = line.decode(); self.sent.append(line)
            if self.state == "off": continue
            self.queue.append((line + "\r\n" + self.respond(line)).encode())

    def listing(self): return "Directory of flash:/\r\n" + "\r\n".join(f"  {i + 2}  -rwx  {len(t) + 100}  <date>               {n}" for i, (n, t) in enumerate(self.files.items())) + "\r\n16128000 bytes available"

    def respond(self, line):
        if self.state == "asking":
            if line == "y": self.files.pop("config.text"); self.files.pop("vlan.dat"); self.state = "loader"; return "switch: "
            self.state = "off"; return ""
        if self.state == "loader":
            if line == "boot": self.state = "asks" if "config.text" not in self.files else "locked"; return "Loading \"flash:c3750e-universalk9-mz.bin\"...@@@@@\r\n" + self.ask()
            words = line.split(); out = ""
            if words[:1] == ["rename"]: self.files[words[2].split(":")[1]] = self.files.pop(words[1].split(":")[1])
            elif words[:1] == ["dir"]: out = self.listing() + "\r\n"
            elif line == "load_helper": out = "Unknown cmd: load_helper\r\n"
            return out + "switch: "
        if self.state == "asks" and line == "no": self.state = "exec"; self.demo = DemoTransport(new=True); return "\r\nPress RETURN to get started!\r\n"
        if self.state in ("asks", "locked"): return self.ask()
        if self.state == "exec":
            if line == "enable": self.state = "priv"
            return f"\r\n{self.demo.host}" + ("#" if self.state == "priv" else ">")
        if self.state == "copying":
            self.state, self.demo = "priv", self.old; return "8123 bytes copied in 1.2 secs\r\nOLD-CORE#"
        if line.startswith("copy flash:"): self.state = "copying"; return "Destination filename [running-config]? "
        if line.startswith("more flash:"): out = self.files[line.split(":")[1]]
        else: out = self.demo.command(line) if line else ""
        if line == "write memory": self.files["config.text"] = self.demo.running()
        return out.replace("\n", "\r\n") + f"\r\n{self.demo.host}#"

    def ask(self): return "\r\nWould you like to enter the initial configuration dialog? [yes/no]: " if self.state == "asks" else "\r\nUser Access Verification\r\n\r\nPassword: "

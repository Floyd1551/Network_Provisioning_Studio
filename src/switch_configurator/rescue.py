"""Get into a second-hand Cisco Catalyst whose password nobody knows, over its console cable. No GUI dependencies.

It follows Cisco's own procedure for the 2960, 3560 and 3750 families. Someone has to stand at the switch and hold its
Mode button. The saved configuration is renamed, never deleted. The one exception is a switch whose owner turned password
recovery off: that switch can only erase itself, and only after the user agrees.
"""
from dataclasses import dataclass, field
import re
import time
from .console_probe import Cancelled, clean
from .driver import ERROR
from .transport import Login

PROMPT = re.compile(r"(?:^|\n)switch:\s*$")
DISABLED = re.compile(r"password-recovery mechanism[\s\S]*?disabled[\s\S]*\(y/n\)\s*\??\s*$", re.I)
NORMAL = re.compile(r"Press RETURN to get started|User Access Verification|(?:^|\n)(?:Username|Password): *$")
GUIDES = (("Catalyst 3650, 3850 and 9000", "https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/software/release/17-9/configuration_guide/sys_mgmt/b_179_sys_mgmt_9300_cg/troubleshooting_the_software_configuration.html"),
          ("Cisco 2900 routers", "https://www.cisco.com/c/en/us/support/docs/routers/2800-series-integrated-services-routers/112033-c2900-password-recovery-00.html"),
          ("Juniper EX", "https://networkingdocs.hpe.com/documentation/us/en/software/junos/user-access/topics/topic-map/recovering-root-password.html"))


@dataclass(repr=False)
class Plan:
    """What will be sent to bring the old configuration back with a new login."""
    username: str
    password: str
    commands: list = field(default_factory=list)

    @property
    def shown(self): return [c.replace(self.password, "(hidden)") for c in self.commands]


class Rescue:
    def __init__(self, transport, keep=True, log=lambda text: None):
        self.transport, self.keep, self.log = transport, keep, log
        self.saved_as, self.old = "", ""  # the renamed configuration, and its text. The text is never logged.
        transport.boot_limit, transport.login, transport.progress = 1500, self.answer, log

    def answer(self, request):
        if request.kind == "setup": return Login()  # skips the empty switch's own questions
        raise RuntimeError("The switch still asks for a login, so its configuration was not set aside. Start again from the first step.")

    # ---- Phase 1: wait for the boot loader

    def wait(self, limit=1800):
        """"loader" once the switch waits for instructions, or "disabled" when it can only erase itself."""
        if self.transport.serial is None: self.transport._open()
        port, text, begun = self.transport.serial, "", time.monotonic()
        end = begun + limit
        port.write(b"\r")  # it may be waiting already
        while time.monotonic() < end:
            if self.transport.stopped.is_set(): raise Cancelled("Stopped. Nothing was changed.")
            chunk = port.read(max(1, port.in_waiting))
            if chunk: text = clean(text + chunk.decode("utf-8", errors="replace"))[-6000:]; continue
            if DISABLED.search(text): return "disabled"
            if PROMPT.search(text): self.log("The switch is waiting for instructions."); return "loader"
            if NORMAL.search(text) and time.monotonic() - begun < 5: self.log("The switch is running. Unplug its power to begin."); text = ""
            elif NORMAL.search(text): self.log("The switch started normally, so the button was let go too early or pressed too late. Unplug its power and try again."); text = ""
        raise TimeoutError("The switch did not reach its recovery prompt. Nothing was changed.")

    def refuse_erase(self):
        """Let the switch start as if nothing had happened."""
        self.transport.serial.write(b"n\r")

    def accept_erase(self):
        """The switch deletes its configuration and VLAN list itself. Only after the user agreed."""
        self.keep = False
        self.log("The switch is erasing its configuration…")
        self.loader("y", 180)

    # ---- Phase 2: set the configuration aside and start

    def loader(self, command, limit=60):
        port, text, end = self.transport.serial, "", time.monotonic() + limit
        port.reset_input_buffer(); port.write(command.encode("ascii") + b"\r")
        while time.monotonic() < end:
            if self.transport.stopped.is_set(): raise Cancelled("Stopped while the switch was at its recovery prompt. Unplug its power and plug it in again to start it.")
            chunk = port.read(max(1, port.in_waiting))
            if chunk: text = clean(text + chunk.decode("utf-8", errors="replace"))
            elif PROMPT.search(text): return PROMPT.sub("", text).split("\n", 1)[-1]
        raise TimeoutError(f"The switch did not answer {command}. Unplug its power, plug it in again and start over.")

    def files(self):
        listing = self.loader("dir flash:")
        found = [m[1] for line in listing.splitlines() if (m := re.match(r"^\s*\d+\s+[-drwx]{4}\s+\d+\s.*?(\S+)\s*$", line))]
        if not found: raise RuntimeError("The switch's storage could not be read, so nothing was changed. Unplug its power, plug it in again and start over.")
        return found

    def set_aside(self, name, files):
        spare = next(n for n in (f"{name}.old", *(f"{name}.old{i}" for i in range(2, 50))) if n not in files)
        self.log(f"Renaming {name} to {spare}…")
        self.loader(f"rename flash:{name} flash:{spare}")
        now = self.files()
        if name in now or spare not in now: raise RuntimeError(f"The switch did not rename {name}. Unplug its power, plug it in again and start over.")
        return spare

    def start(self):
        """Rename the configuration, start the switch without it, and read what it was."""
        self.log("Preparing the switch's storage. This can take a minute…")
        self.loader("flash_init", 240)
        self.loader("load_helper")  # not every model has it, and none of the steps here depend on it
        files = self.files()
        if "config.text" in files: self.saved_as = self.set_aside("config.text", files)
        else: self.log("There is no saved configuration on this switch.")
        if not self.keep and "vlan.dat" in files: self.set_aside("vlan.dat", files)
        self.log("Starting the switch. This usually takes 5 to 10 minutes…")
        self.transport.serial.reset_input_buffer(); self.transport.serial.write(b"boot\r")
        self.transport._establish(b"", True)
        self.log("The switch is open.")
        self.transport.command("terminal length 0")
        if self.keep and self.saved_as:
            self.old = self.transport.command(f"more flash:{self.saved_as}")
            if not re.search(r"(?m)^hostname \S+", self.old) or not re.search(r"(?m)^end\s*$", self.old): self.old = ""

    # ---- Phase 3: bring it back with a new login

    def cannot_restore(self):
        """Why the old configuration cannot be brought back here, or an empty text."""
        kept = f" It is still on the switch as {self.saved_as}." if self.saved_as else ""
        if not self.keep: return "You chose to start fresh." + kept
        if not self.saved_as: return "This switch had no saved configuration."
        if not self.old: return "The old configuration could not be read completely." + kept
        if re.search(r"(?m)^aaa new-model", self.old): return "The old configuration has its own login rules (aaa new-model), which could lock you out again." + kept
        console = re.search(r"(?m)^line con 0\s*\n((?:[ \t][^\n]*\n)*)", self.old)
        if console and re.search(r"(?m)^\s+speed (?!9600\b)\d", console[1]): return "The old configuration changes the speed of the console, which would cut this connection halfway." + kept
        return ""

    def plan(self, username, password):
        if self.cannot_restore(): raise ValueError(self.cannot_restore())
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{0,31}", username): raise ValueError("Username: use letters, numbers, dots, hyphens or underscores, starting with a letter.")
        if not re.fullmatch(r"[!->@-~]{8,25}", password): raise ValueError("Password: use 8 to 25 characters, without spaces or question marks.")
        if password == username: raise ValueError("Password: choose something other than the username.")
        if re.search(rf"(?mi)^username {re.escape(username)} ", self.old): raise ValueError(f"The old configuration already has a login named {username}. Choose another username.")
        commands = [f"copy flash:{self.saved_as} system:running-config", "configure terminal", f"username {username} privilege 15 secret {password}", f"enable secret {password}"]
        # Settings merged into a running switch leave these off, as Cisco's guide warns.
        for number, body in re.findall(r"(?m)^interface Vlan(\d+)\s*\n((?:[ \t][^\n]*\n)*)", self.old):
            if not re.search(r"(?m)^\s+shutdown\s*$", body): commands += [f"interface Vlan{number}", "no shutdown", "exit"]
        for line in ["con 0", *dict.fromkeys(re.findall(r"(?m)^line (vty \d+(?: \d+)?)\s*$", self.old))]: commands += [f"line {line}", "login local", "exit"]
        return Plan(username, password, commands + ["end", "write memory"])

    def hostname(self): return re.search(r"(?m)^hostname (\S+)", self.old)[1]

    def restore(self, plan):
        hide = lambda text: text.replace(plan.password, "(hidden)")
        copy, *settings, save = plan.commands
        self.log("> " + copy)
        self.transport.rename(self.hostname())
        try:
            answer = self.transport.answer(copy, question=r"Destination filename \[running-config\]\?", reply="")
            if "bytes copied" not in answer: raise RuntimeError("The switch did not load the old configuration.")
            for command in settings:
                self.log("> " + hide(command)); output = self.transport.command(command)
                if ERROR.search(output): raise RuntimeError(f"The switch refused {hide(command)}:\n{hide(output)}")
            self.log("Checking that the new login is in place…")
            running = self.transport.command("show running-config")
            console = re.search(r"(?m)^line con 0\s*\n((?:[ \t][^\n]*\n?)*)", running)
            if not re.search(rf"(?m)^username {re.escape(plan.username)} privilege 15 secret ", running) or not console or not re.search(r"(?m)^\s+login local\s*$", console[1]): raise RuntimeError("The new login was not found in the switch's settings.")
            self.log("> " + save)
            if "[OK]" not in self.transport.command(save): raise RuntimeError("The switch did not confirm that it saved the settings.")
        except Exception as error:
            raise RuntimeError(hide(f"{error}\nThe old configuration is still on the switch as {self.saved_as}. Unplug the switch's power and plug it in again; it then starts without a configuration or a password.")) from None

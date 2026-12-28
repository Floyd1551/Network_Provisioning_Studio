"""First-time setup of a new or erased switch: name, address and a login. Cisco IOS / IOS-XE. No GUI dependencies."""
from dataclasses import dataclass, field
import ipaddress
import re
from .model import ChangeSet


@dataclass(repr=False)
class Answers:
    hostname: str
    username: str
    password: str
    address: str = ""  # such as 192.168.1.2/24; empty asks the network's router for one (DHCP)
    gateway: str = ""
    vlan: int = 1
    remote: bool = True  # allow logging in over the network with SSH
    domain: str = "lan"
    lock_console: bool = False


@dataclass(repr=False)
class SetupPlan:
    device: object
    answers: Answers
    commands: list = field(default_factory=list)
    interface: str = ""  # the address line that must be read back

    @property
    def shown(self): return [command.replace(self.answers.password, "(hidden)") for command in self.commands]


def supported(device): return getattr(device, "driver_id", "") == "cisco_ios" and "ports" in device.__dict__


def looks_new(device):
    """A switch that still has its factory name and no login of its own."""
    return supported(device) and device.hostname in ("Switch", "Router") and not re.search(r"(?m)^username ", device.running)


def check(answers, device):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,61}[A-Za-z0-9]", answers.hostname): raise ValueError("Name: use 2 to 63 letters, numbers and hyphens, starting with a letter.")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{0,31}", answers.username): raise ValueError("Username: use letters, numbers, dots, hyphens or underscores, starting with a letter.")
    if not re.fullmatch(r"[!->@-~]{8,64}", answers.password): raise ValueError("Password: use 8 to 64 characters, without spaces or question marks.")
    if answers.password in (answers.username, answers.hostname): raise ValueError("Password: choose something other than the name or username.")
    if answers.vlan not in device.vlans: raise ValueError(f"VLAN {answers.vlan} does not exist on this switch yet.")
    if answers.remote and not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,60}[A-Za-z0-9])?", answers.domain): raise ValueError("Domain: use letters, numbers, dots and hyphens, such as home.lan.")
    if not answers.address:
        if answers.gateway: raise ValueError("Leave the gateway empty when the address is given out automatically.")
        return None
    try: address = ipaddress.IPv4Interface(answers.address)
    except ValueError: raise ValueError("Address: write it like 192.168.1.2/24.") from None
    network = address.network
    if "/" not in answers.address or not 8 <= network.prefixlen <= 30: raise ValueError("Address: add the network size, such as /24.")
    if address.ip in (network.network_address, network.broadcast_address) or address.ip.is_multicast or address.ip.is_loopback or address.ip.is_unspecified: raise ValueError(f"{address.ip} cannot be used by a device.")
    if answers.gateway:
        try: gateway = ipaddress.IPv4Address(answers.gateway)
        except ValueError: raise ValueError("Gateway: write it like 192.168.1.1.") from None
        if gateway not in network or gateway == address.ip: raise ValueError(f"The gateway is your router, so it needs its own address inside {network}.")
    return address


def plan(service, answers):
    if not service.transport.simulated and not hasattr(service.transport, "rename"): raise ValueError("Use a console cable for first-time setup. Changing the address over the network would cut the connection.")
    device = service.discover()
    if not supported(device): raise ValueError("First-time setup is available for Cisco IOS and IOS-XE switches only.")
    address = check(answers, device)
    if re.search(r"(?m)^aaa new-model", device.running): raise ValueError("This switch already has its own login rules (aaa new-model). Change them in Raw console, so that nobody is locked out.")
    commands = ["configure terminal", "hostname " + answers.hostname, f"username {answers.username} privilege 15 secret {answers.password}"]
    line = f"ip address {address.ip} {address.netmask}" if address else "ip address dhcp"
    commands += [f"interface Vlan{answers.vlan}", line, "no shutdown", "exit"]
    if answers.gateway: commands.append(("ip route 0.0.0.0 0.0.0.0 " if re.search(r"(?m)^ip routing\s*$", device.running) else "ip default-gateway ") + answers.gateway)
    if answers.remote:
        ssh = service.execute("show ip ssh", required=False)
        if "SSH" not in ssh or re.search("Invalid input", ssh): raise ValueError("This switch's software has no SSH, the secure way to log in over the network. Clear that choice to continue with the console cable only.")
        commands.append("ip domain-name " + answers.domain)
        if not re.search(r"SSH Enabled", ssh): commands.append("crypto key generate rsa general-keys modulus 2048")
        commands.append("ip ssh version 2")
        for first, last in re.findall(r"(?m)^line vty (\d+)(?: (\d+))?\s*$", device.running) or [("0", "4")]:
            commands += [f"line vty {first} {last}".strip(), "login local", "transport input ssh", "exit"]
    if answers.lock_console: commands += ["line con 0", "login local", "exit"]
    return SetupPlan(device, answers, commands + ["end"], line)


def mismatches(service, plan, after):
    answers, problems = plan.answers, []
    if after.hostname != answers.hostname: problems.append(f"Name: expected {answers.hostname}, read {after.hostname}")
    if not re.search(rf"(?m)^username {re.escape(answers.username)} privilege 15 (?:secret|password) ", after.running): problems.append(f"Login {answers.username} is missing")
    block = re.search(rf"(?ms)^interface Vlan{answers.vlan}\s*\n(.*?)^\S", after.running)
    lines = [line.strip() for line in block[1].splitlines()] if block else []
    if plan.interface not in lines or "shutdown" in lines: problems.append(f"Vlan{answers.vlan} does not have the address yet")
    if answers.gateway and not re.search(rf"(?m)^ip (?:default-gateway|route 0\.0\.0\.0 0\.0\.0\.0) {re.escape(answers.gateway)}\s*$", after.running): problems.append("The gateway is missing")
    if answers.remote and "SSH Enabled" not in service.execute("show ip ssh", required=False): problems.append("SSH is not running")
    return problems


def carry_out(service, plan):
    if service.driver.id != plan.device.driver_id: raise RuntimeError("This setup belongs to another device; review it again.")
    current = service.execute(service.driver.running_command)
    if service.driver.normalize_config(current) != service.driver.normalize_config(plan.device.running): raise RuntimeError("The configuration changed since you reviewed it. Nothing was sent; review it again.")
    path = service.store.begin(plan.device, ChangeSet(), plan.shown)
    service.secrets = (plan.answers.password,)
    def deploy():
        for command in plan.commands:
            if command.startswith("hostname "): service.transport.rename(plan.answers.hostname)
            if not command.startswith("crypto key"): service.execute(command); continue
            made = service.execute(command, required=False)  # its progress lines start with %, like errors do
            if re.search(r"(?i)% ?(?:invalid|incomplete|ambiguous|unrecognized|please|error)|not allowed", made): raise RuntimeError("The switch could not create its SSH key:\n" + made)
    try: return service.carry_out(path, deploy, lambda after: mismatches(service, plan, after))
    finally: service.secrets = ()

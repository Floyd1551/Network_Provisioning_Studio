import copy
import difflib
import re
from dataclasses import dataclass, field
import time
from . import port_errors
from .connected import ERROR, Links, attach, read_links
from .vendors.library import Equipment
from .model import ChangeSet, interface_name
from .readback import block, with_block, with_row
from .provisioning.console import BEFORE, RouterSession, open_session, recognize
from . import hardening
from .bundles import summary, touched
from .vendors import conceal, get_driver, identify, probes

FEW = 12  # up to this many changed ports are read one by one; beyond that, whole tables are faster


@dataclass
class Preview:
    device: object
    changes: object
    commands: list[str]
    diff: str


@dataclass
class Connected:
    """What is plugged in. Reading it never fails a session; lost means the console stopped answering."""
    links: Links
    outputs: dict
    problem: str = ""
    lost: bool = False
    reasons: dict = field(default_factory=dict)  # why the device stopped each stopped port
    kept: bool = False  # nothing was read, because only a change was read back

    def add_to(self, device):
        attach(device, self.links); device.evidence |= self.outputs
        for name, reason in self.reasons.items():
            if name in device.ports: device.ports[name].metadata["stopped"] = reason


class Service:
    def __init__(self, transport, store, log=lambda text: None, driver_id="auto"):
        self.transport, self.store, self.log = transport, store, log
        self.driver = None if driver_id == "auto" else get_driver(driver_id)
        self.routed = False
        self.known = None  # the last reading of this switch
        self.settle = 0 if transport.simulated else 5  # seconds a link gets to come back up after a change
        self.seen = ""  # what an unknown device said about itself
        self.secrets = ()  # passwords being sent now; they never reach the log, the history or an error message

    def hide(self, text):
        for secret in self.secrets: text = text.replace(secret, "(hidden)")
        return text

    def open_router(self, driver_id):
        self.driver, self.routed = None, True
        return open_session(driver_id, self.transport, self.store, self.log)

    def execute(self, command, required=True):
        self.log("> " + self.hide(command))
        slow = command.startswith("crypto key generate") and hasattr(self.transport, "answer")
        try: output = self.hide(self.transport.answer(command) if slow else self.transport.command(command))
        except Exception as error:
            if self.secrets: raise RuntimeError(self.hide(str(error))) from None
            raise
        if self.driver: output = self.driver.conceal(output)
        self.log(output or "(prompt returned)")
        if required and (self.driver or get_driver("cisco_ios")).is_error(output): raise RuntimeError(f"Device rejected {self.hide(command)}:\n{output}")
        return output

    def connect(self):
        try:
            self.log("[stage] Opening " + str(getattr(self.transport, "port", "device connection")) + (f" at {self.transport.baud} baud…" if getattr(self.transport, "baud", None) else "…"))
            self.transport.progress = self.log
            self.transport.connect()
            self.log("[stage] Identifying device OS…")
            # Only read-only identity probes precede platform-specific session setup.
            style = getattr(self.transport, "prompt_style", None)
            for command in (self.driver.version_command,) if self.driver else probes(style):
                if command in BEFORE and self.driver is None: self.execute(BEFORE[command], required=False)
                self.log("> " + command)
                output = getattr(self.transport, "probe", self.transport.command)(command)
                output = conceal(command, output)
                self.seen += output + "\n"
                self.log(output)
                router = recognize(command, output) if self.driver is None or self.driver.id in ("cisco_ios", "juniper_junos") else None
                if router: return self.open_router(router)
                if self.driver:
                    if not self.driver.matches(output): raise ValueError(f"Device identity does not match selected {self.driver.label}.")
                    break
                detected = identify(output, command)
                if detected:
                    self.driver = detected
                    break
            if self.driver is None: raise ValueError("Unknown or unsupported device OS. Select the correct platform or use raw console; no configuration was sent.")
            self.log("Platform: " + self.driver.label)
            if self.driver.id == "juniper_junos" and hasattr(self.transport, "timeout"):
                self.transport.timeout = max(self.transport.timeout, 90)
            # Libraries cover many models, and some lack a paging command. Output that still pages stops discovery.
            for command in self.driver.setup: self.execute(command, required=not self.driver.prompt)
            try: return self.discover()
            except RuntimeError as error:
                # A Cisco without these switch commands is a router whose model is not in the list.
                if self.driver.id != "cisco_ios" or not re.match(r"Device rejected show (?:interfaces status|vlan brief)", str(error)): raise
                return self.open_router("ios_router")
        except Exception:
            self.transport.close()
            raise

    def discover(self):
        if self.driver is None: raise RuntimeError("Connect and identify a platform first.")
        self.log("[stage] Reading device configuration and interface status…")
        outputs = {cmd: self.read(cmd) for cmd in self.driver.required}
        for cmd in self.driver.optional: outputs[cmd] = self.read(cmd, required=False)
        self.known = self.driver.parse(outputs)
        return self.known

    def read(self, command, required=True): return self.driver.clean(command, self.execute(command, required))

    def reread(self, known, outputs=()):
        """Read the settings and port states again, but not the software, the hardware or what is plugged in."""
        self.log("[stage] Reading settings and port states…")
        outputs = dict(outputs)
        for cmd in self.driver.required:
            if cmd != self.driver.version_command and cmd not in outputs: outputs[cmd] = self.read(cmd)
        for cmd in self.driver.live:
            if cmd in known.evidence: outputs[cmd] = self.read(cmd, required=False)
        return self.rebuild(known, outputs)

    def rebuild(self, known, outputs):
        """The device as known, with newer answers in place of the old ones."""
        used = {cmd: known.evidence[cmd] for cmd in (*self.driver.required, *self.driver.optional) if cmd in known.evidence}
        device = self.driver.parse(used | outputs)
        device.evidence, device.settled = known.evidence | device.evidence, True
        for name, port in device.ports.items():
            old = known.ports.get(name)
            if old is None: continue
            if port.status == old.status: port.neighbors, port.neighbor, port.addresses = old.neighbors, old.neighbor, old.addresses
            elif port.status != "connected": port.neighbors, port.neighbor, port.addresses = [], "None reported", []
            if port.status == old.status and "stopped" in old.metadata: port.metadata["stopped"] = old.metadata["stopped"]
        if self.driver.reason_command and any(p.status == "err-disabled" and "stopped" not in p.metadata for p in device.ports.values()):
            for name, reason in port_errors.read(self.read(self.driver.reason_command, required=False)).items():
                if name in device.ports: device.ports[name].metadata["stopped"] = reason
        self.known = device
        return device

    def newer(self, device, names=(), whole=False):
        """The device's configuration if it is no longer the one in this reading, or None. names are checked line by line."""
        self.log("[stage] Checking that nothing else changed…")
        stamp = self.driver.stamp(device.running)
        # The stamp moves when someone leaves configuration mode, so ports about to be changed are compared as well.
        if stamp and not whole and len(names) <= FEW and self.driver.stamp(self.read(self.driver.stamp_command, required=False)) == stamp \
                and all(block(self.read(self.driver.port_command.format(name), required=False), name) == block(device.running, name) for name in names): return None
        running, same = self.read(self.driver.running_command), self.driver.normalize_config
        return None if same(running) == same(device.running) else running

    def read_change(self, known, changes):
        """Read back only what a change touched. Anything unexpected leads to a wider reading."""
        driver, names = self.driver, list(changes.ports)
        if not driver.port_command or not names or len(names) > FEW or changes.vlans or changes.removed or changes.bundles or changes.system: return self.reread(known)
        self.log("[stage] Reading back the changed ports…")
        running, status, power = known.running, known.evidence[driver.status_command], known.evidence.get("show power inline", "")
        for name in names:
            lines = block(self.read(driver.port_command.format(name), required=False), name)
            if not lines or not block(running, name): return self.reread(known)
            running = with_block(running, name, lines)
        stamp = driver.stamp(self.read(driver.stamp_command, required=False))
        running, marked = re.subn(r"(?m)^! (?:Last|No) configuration change.*$", lambda _: stamp, running, count=1)
        if not stamp or not marked: return self.reread(known)
        running = re.sub(r"(?m)^Current configuration : .*\n", "", running)  # its size is no longer right
        def row(name): return lambda line: bool(line.split()) and interface_name(line.split()[0]) == name
        end = time.monotonic() + self.settle  # shared by all ports
        for name, patch in changes.ports.items():
            belongs = row(name)
            while True:
                table = with_row(status, belongs, self.read(driver.port_status.format(name), required=False))
                if table is None: return self.reread(known)
                waiting = re.search(r"\snotconnect\s", next(filter(belongs, table.splitlines()))) and (patch.get("enabled") or known.ports[name].status == "connected")
                if not waiting or time.monotonic() >= end: break
                time.sleep(1)
            status = table
            if known.ports[name].poe != "unknown" and {"enabled", "poe"} & set(patch): power = with_row(power, belongs, self.read(driver.port_power.format(name), required=False)) or power
        outputs = {driver.running_command: running, driver.status_command: status}
        return self.rebuild(known, outputs | ({"show power inline": power} if power else {}))

    def read_connected(self, device):
        if isinstance(device, (Equipment, RouterSession)): return Connected(Links(None, None), {})
        if device.settled: return Connected(Links(None, None), {}, kept=True)
        outputs, problem, lost, answers, reasons = {}, "", False, {"neighbor": [], "address": []}, {}
        try:
            if self.driver.reason_command and any(port.status == "err-disabled" for port in device.ports.values()):
                self.log("[stage] Reading why ports were stopped…")
                outputs[self.driver.reason_command] = self.execute(self.driver.reason_command, required=False)
                reasons = port_errors.read(outputs[self.driver.reason_command])
            self.log("[stage] Reading neighbors…")
            for cmd in self.driver.neighbor_commands:
                outputs[cmd] = self.execute(cmd, required=False); answers["neighbor"].append(outputs[cmd])
            self.log("[stage] Reading learned addresses…")
            for cmd in self.driver.address_commands:
                outputs[cmd] = self.execute(cmd, required=False)
                if self.driver.is_error(outputs[cmd]) or ERROR.search(outputs[cmd]): continue
                answers["address"].append(outputs[cmd]); break
        except Exception as error:
            problem = str(error)
            lost = hasattr(self.transport, "alive") and not self.transport.alive()
        links = read_links(device, answers["neighbor"], answers["address"])
        return Connected(links, outputs, problem, lost, reasons)

    def discover_all(self):
        """Full discovery including what is connected, for evidence captures."""
        device = self.discover()
        if isinstance(device, Equipment): return device
        found = self.read_connected(device)
        if found.lost: raise RuntimeError("The device stopped answering: " + found.problem)
        found.add_to(device)
        return device

    def review_state(self, changes):
        """The switch as it is now, reading no more than is needed to be sure of it."""
        known, driver = self.known, self.driver
        if known is None or driver.version_command not in known.evidence: return self.discover()
        running = self.newer(known)
        if running is not None: return copy.deepcopy(self.reread(known, {driver.running_command: running}))
        vlans = changes.vlans or changes.removed or changes.bundles or any({"access_vlan", "voice_vlan", "native_vlan", "allowed_vlans"} & set(patch) for patch in changes.ports.values())
        if vlans and driver.vlan_command and driver.vlan_command != driver.running_command: known = self.rebuild(known, {driver.vlan_command: self.read(driver.vlan_command)})
        return copy.deepcopy(known)

    def preview(self, changes):
        changes = copy.deepcopy(changes)
        device = self.review_state(changes)
        self.ask_smart_install(changes, device)
        self.driver.prepare(self, changes, device)
        generated = self.driver.commands(changes, device)
        before, after = [], []
        for name, patch in changes.ports.items():
            for key, value in patch.items():
                before.append(f"{name}: {key} = {device.ports[name].config[key]}\n")
                after.append(f"{name}: {key} = {value}\n")
        for number, name in changes.vlans.items():
            before.append(f"VLAN {number}: {device.vlans.get(number, '(absent)')}\n")
            after.append(f"VLAN {number}: {name}\n")
        for number, patch in changes.bundles.items():
            old = device.bundles.get(number)
            before.append(f"{old.name}: {', '.join(old.ports)}; {old.config}\n" if old else f"Bundle {number}: (absent)\n")
            after.append(summary(patch, device, number) + "\n")
        for key, value in changes.system.items(): before.append(hardening.words(key, not value) + "\n"); after.append(hardening.words(key, value) + "\n")
        for number in changes.removed: before.append(f"VLAN {number}: {device.vlans.get(number)}\n"); after.append(f"VLAN {number}: (absent)\n")
        diff = "".join(difflib.unified_diff(before, after, fromfile="Current configuration model", tofile="Requested configuration model"))
        return Preview(device, changes, generated, diff or "No modeled value changes. Commands will still be sent.")

    def apply(self, preview):
        # Comparing with the reviewed snapshot protects it from concurrent edits.
        if self.driver is None or self.driver.id != preview.device.driver_id: raise RuntimeError("Preview belongs to another platform; review again.")
        if self.driver.commands(preview.changes, preview.device) != preview.commands: raise RuntimeError("Preview was modified; review again.")
        # A bundle is more than its ports, so then the whole configuration is compared.
        if self.newer(preview.device, list(preview.changes.ports), bool(preview.changes.bundles or preview.changes.system)) is not None:
            raise RuntimeError("Configuration changed since preview. Nothing applied; generate a new preview.")
        path = self.store.begin(preview.device, preview.changes, preview.commands)
        return self.carry_out(path, lambda: self.driver.deploy(self, preview), lambda after: self.driver.verify(preview.changes, after), [*preview.changes.ports, *(n for n in touched(preview.device, preview.changes) if n not in preview.changes.ports)],
                              lambda: self.ask_smart_install(preview.changes, self.read_change(preview.device, preview.changes)), lambda: self.reread(preview.device))

    def ask_smart_install(self, changes, device):
        """This setting is not in the configuration, so it is read only when it matters."""
        if "smart_install" in changes.system: self.read_smart_install(device)
        return device

    def read_smart_install(self, device):
        output = self.execute(hardening.SMART_INSTALL, required=False)
        device.system["smart_install"] = hardening.smart_install(output, self.driver.is_error(output))

    def health(self, device, trial=False):
        """Judge the switch as it was last read. Only Smart Install is asked for now."""
        from .health import check
        if device.driver_id == "cisco_ios": self.read_smart_install(device)
        return check(device, trial)

    def carry_out(self, path, deploy, verify, ports=(), result=None, recheck=None):
        """Send reviewed commands, read the result and record how it went. recheck reads more widely, after a failure."""
        transcript = []
        notices = []
        original_log = self.log
        def capture(text):
            transcript.append(text)
            if re.search(r"(?im)^%?Warning:", text): notices.append("Device CLI advisory; see transcript")
            # Preserve evidence command-by-command, even if this process is interrupted.
            with (path / "transcript.txt").open("a", encoding="utf-8") as file: file.write(text + "\n")
            original_log(text)
        self.log = capture
        after = None
        try:
            deploy()
            after = (result or self.discover)()
            mismatches = verify(after)
            if mismatches: raise RuntimeError("Verification failed:\n" + "\n".join(mismatches))
            bad_ports = [n for n in ports if after.ports[n].status in ("err-disabled", "suspended", "inactive")]
            bad_ports.extend(notices)
            status = "verified with warnings" if bad_ports else "verified"
            self.store.finish(path, status, "\n".join(transcript), after)
            return after, str(path), bad_ports
        except Exception as error:
            capture("FAILED / PARTIAL: " + str(error))
            try:
                after = self.known = None
                self.driver.recover(self)
                after = (recheck or self.discover)()
            except Exception as recovery: capture("After-state capture failed: " + str(recovery))
            self.store.finish(path, "failed / possibly partial", "\n".join(transcript), after)
            raise RuntimeError(f"Deployment failed; changes may be partial.\n{error}\nEvidence: {path}\nRefresh before making further changes.") from error
        finally:
            self.log = original_log

    def plan_setup(self, answers):
        from .first_setup import plan
        return plan(self, answers)

    def run_setup(self, plan):
        from .first_setup import carry_out
        return carry_out(self, plan)

    def standing(self, device):
        """Whether the latest change is only running ("trial") or written to memory ("kept"), and its folder."""
        return self.store.standing(device, self.driver.normalize_config) if self.driver and self.driver.save_command else ("", "")

    def save_startup(self, device):
        from .startup import save
        self.log("[stage] Saving to startup configuration…")
        return save(self, self.store, driver_id=device.driver_id, platform=device.platform, hostname=device.hostname, running=device.running, normalize=self.driver.normalize_config)

    def details(self, device, title, keys):
        """Read the settings of selected entries that the first discovery left out."""
        table = next(t for t in device.layout if t.title == title)
        device = copy.deepcopy(device)
        for key, command in self.driver.detail_commands(device, title, keys).items():
            values = table.values(self.execute(command))
            if not any(values.values()): raise RuntimeError(f"The answer to {command} was not recognized. Use Raw console for this item.")
            next(row for row in device.tables[title] if row[table.key] == key).update(values)
        return device

    def act(self, plan):
        """Carry out one reviewed equipment action, and read the device again to see whether it worked."""
        if self.driver is None or self.driver.id != plan.device.driver_id: raise RuntimeError("This change belongs to another device; review it again.")
        self.log("[stage] Checking that nothing has changed…")
        title = plan.action.table
        if title:
            key = next(t.key for t in plan.device.layout if t.title == title)
            keys = [row[key] for row in plan.rows]
            now = {row[key]: row for row in self.details(self.discover(), title, keys).tables[title]}
            columns = {name for command in plan.action.commands for name in re.findall(r"\{(\w+)\}", command)} - {"value"} | {plan.action.prove or key}
        else: key, keys, now, columns = "", [], {}, set()
        fresh = plan.device if title else self.discover()
        changed = not title and (fresh.hostname != plan.device.hostname or fresh.facts.get(plan.action.prove) != plan.device.facts.get(plan.action.prove))
        # Counters such as connected clients may move; only what the command relies on must be the same.
        if changed or title and any(row[key] not in now or any(now[row[key]][c] != row[c] for c in columns) for row in plan.rows): raise RuntimeError("The device changed since you reviewed this. Nothing was sent; refresh and review again.")
        path = self.store.begin(plan.device, ChangeSet({row.get(key, "device"): {plan.action.label: plan.value} for row in plan.rows}), plan.commands)
        transcript, original, after = [], self.log, None
        def capture(text): transcript.append(text); original(text)
        self.log = capture
        try:
            for command in plan.commands: self.execute(command)
            after = self.discover()
            if title and plan.action.prove != key: after = self.details(after, title, keys)
            problems = self.driver.check(plan, after)
            if problems: raise RuntimeError("The device accepted the command, but its state does not show the change:\n" + "\n".join(problems))
        except Exception as error:
            capture("FAILED / PARTIAL: " + str(error))
            self.store.finish(path, "failed / possibly partial", "\n".join(transcript), after)
            raise RuntimeError(f"{plan.action.label} failed or was only partly done.\n{error}\nEvidence: {path}") from error
        finally: self.log = original
        self.store.finish(path, "verified" if plan.action.prove else "sent; not verified", "\n".join(transcript), after)
        return after

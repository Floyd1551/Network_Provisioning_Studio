"""Routers and firewalls reached over a console cable. No Qt, and nothing here changes a device."""
from dataclasses import dataclass
import re
from .drivers import DRIVERS, CISCO_ROUTER

# Identity commands for prompts that only these systems show.
PROBES = {"forti": ("get system status",), "mikrotik": ("/system resource print",), "clish": ("show version all",), "junos": ("show system info",)}
# PAN-OS shows long answers in a viewer that waits for keys. This turns it off for the session only.
BEFORE = {"show system info": "set cli pager off"}


@dataclass
class RouterSession:
    """An open console session with a router or firewall, already read once."""
    service: object
    snapshot: object
    @property
    def hostname(self): return self.snapshot.hostname


def recognize(command, output):
    """The router driver for an identity answer, or None for switches and unknown systems."""
    if command == "show version":
        if re.search(r"NX-OS|Nexus Operating", output, re.I): return None
        if DRIVERS["cisco_asa"]().matches(output): return "cisco_asa"
        if DRIVERS["ios_router"]().matches(output): return "ios_router" if CISCO_ROUTER.search(output) else None
        if DRIVERS["junos_routing"]().matches(output):
            model = re.search(r"(?im)^\s*Model:\s*(\S+)", output)
            return "junos_routing" if model and not re.match(r"(?:ex|qfx)\d", model[1], re.I) else None
        return "sonicwall" if DRIVERS["sonicwall"]().matches(output) else None
    return next((ident for ident in ("fortios", "routeros", "panos", "checkpoint")
                 if DRIVERS[ident].identity_command == command and DRIVERS[ident]().matches(output)), None)


def open_session(driver_id, transport, store, log):
    from .service import ProvisioningService
    service = ProvisioningService(driver_id, transport, store, log, console=True)
    return RouterSession(service, service.open_console())

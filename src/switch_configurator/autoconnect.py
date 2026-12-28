"""Which port to try, and when. Holds no connection and has no Qt or serial dependency."""
from dataclasses import dataclass

RETRY = 15
# Arduino, Espressif, Raspberry Pi, Adafruit, SEGGER, micro:bit/DAPLink: opening these can reset the board.
MAKER_VENDORS = {0x2341, 0x2A03, 0x303A, 0x2E8A, 0x239A, 0x1366, 0x0D28}


@dataclass(frozen=True)
class PortInfo:
    device: str
    description: str
    key: str
    eligible: bool


def describe(port):
    """Identify the adapter itself, so ignoring it survives a COM number change."""
    vid = getattr(port, "vid", None)
    identity = getattr(port, "serial_number", None) or getattr(port, "location", None) or port.device
    key = f"{vid:04x}:{getattr(port, 'pid', None) or 0:04x}:{identity}" if vid is not None else port.device
    return PortInfo(port.device, port.description, key, vid is not None and vid not in MAKER_VENDORS)


class AutoConnect:
    def __init__(self, ignored=()):
        self.ignored, self.ports = set(ignored), {}
        self.held, self.retry_at = set(), {}

    def update(self, ports):
        current = {port.device: port for port in ports}
        added = [port for device, port in current.items() if self.ports.get(device) != port]
        removed = [port for device, port in self.ports.items() if current.get(device) != port]
        for port in added + removed:
            self.held.discard(port.device); self.retry_at.pop(port.device, None)
        self.ports = current
        return added, removed

    def next_port(self, now):
        return next((port for port in self.ports.values() if port.eligible and port.key not in self.ignored
                     and port.device not in self.held and now >= self.retry_at.get(port.device, now)), None)

    def silent(self, device, now): self.retry_at[device] = now + RETRY
    def hold(self, device): self.held.add(device)
    def release(self, device): self.held.discard(device); self.retry_at.pop(device, None)

    def ignore(self, key, on):
        if on: self.ignored.add(key)
        else: self.ignored.discard(key)

"""Why a Cisco switch stopped a port, in plain words. No GUI dependencies."""
import re
from .model import interface_name

COMMAND = "show interfaces status err-disabled"
AGAIN = " Then turn the port off and on again."
REASONS = {
    "gbic-invalid": "The switch does not accept the SFP module in this port. Use a module it supports." + AGAIN,
    "sfp-config-mismatch": "The port's speed or duplex settings do not suit the SFP module in it. Correct the settings or change the module." + AGAIN,
    "bpduguard": "Another switch was plugged into a port meant for computers and phones (BPDU Guard). Unplug it, or turn BPDU Guard off here if it belongs." + AGAIN,
    "psecure-violation": "A device that is not allowed on this port was plugged in (port security). Unplug it, or allow it." + AGAIN,
    "security-violation": "A device failed the port's sign-in check (802.1X). Check the device's sign-in." + AGAIN,
    "link-flap": "The link kept going up and down. Check the cable, the SFP module and the device at the other end." + AGAIN,
    "udld": "The link worked in one direction only. Check both fibers or the cable." + AGAIN,
    "loopback": "The port received its own traffic. Look for a cable that loops back to this switch." + AGAIN,
    "channel-misconfig": "The link group (EtherChannel) is set up differently at the two ends. Make both ends match." + AGAIN,
    "inline-power": "There was a fault with the power sent to the device (PoE). Check the cable and the device." + AGAIN,
    "ilpower": "There was a fault with the power sent to the device (PoE). Check the cable and the device." + AGAIN,
    "storm-control": "Too much broadcast traffic arrived. Look for a network loop or a faulty device." + AGAIN,
    "dhcp-rate-limit": "Too many address requests (DHCP) arrived. Check the connected device." + AGAIN,
    "arp-inspection": "Too many ARP messages arrived. Check the connected device." + AGAIN,
}


def explain(reason): return f"{REASONS[reason]} ({reason})" if reason in REASONS else f"The switch gives this reason: {reason}"


def read(output):
    """{port name: reason} from the switch's table."""
    rows = (re.match(r"^(\S+)\s+(?:.*?\s)?err-disabled\s+(\S+)", line) for line in output.splitlines())
    return {interface_name(row[1]): row[2] for row in rows if row}

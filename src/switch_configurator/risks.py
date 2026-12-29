"""Say in plain words when a change could cut off other equipment, or the user. No GUI dependencies."""
import re
from .bundles import touched

HARMLESS = {"description", "poe"}


def plain_mac(value): return re.sub(r"[^0-9a-f]", "", value.lower())


def carries_network(neighbor):
    """Whether a neighbor passes other devices' traffic. Phones and access points announce a bridge too."""
    text = f"{neighbor.platform} {neighbor.name}".lower()
    if re.search(r"phone|\bsep[0-9a-f]{12}\b", text): return False
    words = neighbor.abilities.lower()
    codes = set(re.findall(r"\b[a-z]\b", words))
    if codes & {"t", "w"} or "phone" in words or "wlan" in words or "access point" in words: return False
    return bool(codes & {"b", "r"} or re.search(r"switch|router|bridge", words) or re.search(r"\b(?:switch|router|catalyst|nexus|procurve|icx\d|ws-c\d|c9[2-6]\d\d)", text))


def risks(device, changes, own_macs=(), over_network=False):
    """One sentence for each port that needs a second look. device must hold what is connected to its ports."""
    own, found = {plain_mac(mac) for mac in own_macs}, []
    bundled = touched(device, changes)
    for name, patch in {**{n: {"bundle": True} for n in bundled}, **changes.ports}.items():
        port = device.ports.get(name)
        if port is not None and patch.get("poe") == "never" and port.poe == "on":
            found.append(f"{name} is powering the device plugged into it. Without power, that device will switch off.")
        if port is None or not set(patch) - HARMLESS: continue
        effect = "This turns the port off." if patch.get("enabled") is False else "This can interrupt it."
        if own & {plain_mac(a.mac) for a in port.addresses or ()}:
            found.append(f"{name} is the port this computer reaches the network through. {effect} You may lose your own connection.")
        others = [n for n in port.neighbors if carries_network(n)]
        if others:
            found.append(f"{name} leads to {' and '.join(n.name for n in others)}. {effect} Everything beyond that link could be cut off.")
        elif port.config["mode"] == "trunk":
            found.append(f"{name} is a trunk, a link that carries several VLANs and usually leads to another switch or access point. {effect}")
        elif len({a.mac for a in port.addresses or ()}) > 4:
            found.append(f"{name} has {len({a.mac for a in port.addresses})} devices behind it, so another switch is probably connected there. {effect}")
    if bundled:
        apart = [device.bundles[n].name for n, patch in changes.bundles.items() if patch.get("ports") == []]
        found.append("Both ends of a bundle must match. Make the same change on the device at the other end, or these links may stay down." if not apart else
                     f"{' and '.join(apart)} will become separate links. If they still lead to the same device, spanning tree should keep all but one of them idle. Without it they form a loop, so unplug the extra cables first.")
    if changes.system.get("http") or changes.system.get("https"): found.append("The switch's own web page stops working. Programs that manage the switch through it stop working too.")
    if over_network and (bundled or any(set(patch) - HARMLESS for patch in changes.ports.values())) and not any("this computer" in text for text in found):
        found.append("You are connected over the network, and the port you use could not be worked out. A console cable is safer for this change.")
    return found

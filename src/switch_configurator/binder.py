"""The site binder: everything known about a network as one printable document. No GUI dependencies.

It is built from what was last read, so it can be made without being connected. It never holds configuration text or passwords.
"""
from datetime import datetime, timezone
from html import escape
import re
from .replace import basics
from .changelog import describe
from .panel_layout import layout, short
from .port_errors import explain
from .topology import COLUMNS, device_kind, host, own_address, rows
from .wording import STATES, plain, plural, when

SECTIONS = {"diagram": "Network diagram", "ports": "Port maps and port lists", "labels": "Cable labels to cut out", "history": "What was changed, and when", "health": "Health check results"}
TINTS = ("#f6dc85", "#d6c8fa", "#f8c4da", "#abe3d8", "#ecd0af", "#bccdf9", "#e0eba6")
STYLE = """<style>
body { font-family:'Segoe UI',Arial,sans-serif; font-size:9pt; color:#111; }
h1 { font-size:20pt; } h2 { font-size:13pt; } p, td, th { font-size:9pt; } .small { font-size:8pt; color:#444; }
table.list { border-collapse:collapse; } table.list td, table.list th { border:1px solid #999; padding:3px; } table.list th { background:#e6e9eb; text-align:left; }
</style>"""


def now(): return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def serials(device):
    text = "\n".join(getattr(device, "evidence", {}).values()) if isinstance(getattr(device, "evidence", None), dict) else ""
    found = re.findall(r"(?im)^\s*(?:system |chassis )?serial (?:number|num|no\.?)\s*[:#]?\s*:?\s*([A-Z0-9-]{5,})\s*$", text) or re.findall(r"(?m)^PID: *\S+ *,.*?\bSN: *([A-Za-z0-9-]{5,})", text)
    return list(dict.fromkeys(found))[:8]


def record(device, findings=()):
    """What the binder keeps about one device."""
    ports = getattr(device, "ports", None)
    ports = ports if isinstance(ports, dict) and all(hasattr(p, "config") for p in ports.values()) else {}
    return {"name": device.hostname, "model": getattr(device, "model", "") or "", "version": getattr(device, "version", "") or "", "platform": getattr(device, "platform", "") or "", "driver": getattr(device, "driver_id", "") or "",
            "kind": device_kind(device), "date": now(), "serials": serials(device), "address": own_address(device),
            "ports": [{"name": n, "status": p.status, "vlan": p.vlan, "speed": p.speed, "watts": p.watts, "config": p.config, "stopped": p.metadata.get("stopped", ""),
                       "neighbors": [[x.name, x.port] for x in p.neighbors], "devices": None if p.addresses is None else len({a.mac for a in p.addresses})} for n, p in ports.items()],
            "vlans": {str(k): v for k, v in (getattr(device, "vlans", None) or {}).items()} if ports else {},
            "bundles": [{"name": b.name, "ports": b.ports, "status": b.status, "config": b.config, "protocol": b.protocol} for b in getattr(device, "bundles", {}).values()],
            "basics": basics(getattr(device, "running", "") or "") if ports else None,
            "findings": [[f.level, f.title, f.why, "" if f.fixable else f.how] for f in findings]}


def table(heads, lines, widths=()):
    size = lambda i: f" width='{widths[i]}%'" if widths else ""
    return ("<table class='list' width='100%' border='1' cellspacing='0' cellpadding='3' style='border-collapse:collapse; border-color:#999'><thead><tr>" + "".join(f"<th align='left' bgcolor='#e6e9eb'{size(i)}>{escape(h)}</th>" for i, h in enumerate(heads)) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in line) + "</tr>" for line in lines) + "</tbody></table>")


def carries(port, vlans):
    c = port["config"]
    if port["vlan"] == "routed": return "Routed"
    if c["mode"] == "trunk" or port["vlan"] == "trunk": return f"Trunk: {'all VLANs' if c['allowed_vlans'] == 'all' else 'VLANs ' + str(c['allowed_vlans']).replace(',', ', ')}"
    return plain("access_vlan", c["access_vlan"], vlans) + (f", voice {c['voice_vlan']}" if c.get("voice_vlan") else "")


def leads_to(port):
    if port["neighbors"]: return ", ".join(name + (f" ({short(there)})" if there else "") for name, there in port["neighbors"])
    count = port["devices"]
    return "" if not count else plural(count, "device")


def port_map(device, colors):
    """The front panel as tables, numbered like the switch itself."""
    ports, result = {p["name"]: p for p in device["ports"]}, []
    for member in layout(list(ports), device["driver"]):
        if member.title: result.append(f"<h3>{escape(member.title)}</h3>")
        for group in member.groups:
            spots = {(c.row, c.column): c for c in group.cells}
            for start in range(0, group.columns, 24):
                span = range(start, min(start + 24, group.columns)); width = 100 / len(span)
                lines = ""
                for row in range(2):
                    if not any((row, col) in spots for col in span): continue
                    lines += "<tr>"
                    for col in span:
                        cell = spots.get((row, col))
                        if cell is None: lines += f"<td width='{width:.2f}%'></td>"; continue
                        p = ports[cell.name]; vlan = "T" if p["vlan"] == "trunk" else "R" if p["vlan"] == "routed" else p["vlan"]
                        state = "×" if p["status"] == "disabled" else "!" if p["status"] == "err-disabled" else vlan
                        lines += f"<td width='{width:.2f}%' align='center' bgcolor='{colors.get(vlan, '#ffffff')}'><span style='font-size:7pt'><b>{escape(cell.label)}</b><br>{escape(state)}</span></td>"
                    lines += "</tr>"
                result.append(f"<p class='small' style='margin-bottom:2px'>{escape(group.title)}</p><table border='1' cellspacing='0' cellpadding='2' width='{len(span) * 100 / 24:.0f}%' style='border-collapse:collapse; border-color:#777'>{lines}</table>")
    return "".join(result) + "<p class='small'>Number under the port: its VLAN. T: trunk. R: routed. ×: turned off. !: stopped by an error.</p>"


def cables(network, records):
    """Both ends of every known cable, once each."""
    result, seen = [], set()
    label = {n.id: n.name for n in network.nodes}
    def add(a, a_port, b, b_port):
        key = frozenset(((host(a), short(a_port).lower()), (host(b), short(b_port).lower())))
        if key not in seen: seen.add(key); result.append((a, short(a_port), b, short(b_port)))
    wanted = {host(r["name"]) for r in records}
    for l in network.links:
        if l.a in label and l.b in label and (l.a_port or l.b_port) and (host(label[l.a]) in wanted or host(label[l.b]) in wanted or not records): add(label[l.a], l.a_port, label[l.b], l.b_port)
    for r in records:
        for p in r["ports"]:
            if not p["neighbors"] and p["config"]["description"] and p["status"] != "disabled": add(r["name"], p["name"], p["config"]["description"], "")
    return result


def device_pages(device, health):
    vlans = {int(k): v for k, v in device["vlans"].items()}
    out = [f"<h1 style='page-break-before:always'>{escape(device['name'])}</h1>"]
    facts = [("Model", device["model"]), ("Serial number", ", ".join(device["serials"])), ("System", device["platform"]), ("Software", device["version"]), ("Address", device["address"]), ("Last read", when(device["date"]))]
    if device["ports"]: facts.append(("Ports in use", f"{sum(p['status'] == 'connected' for p in device['ports'])} of {len(device['ports'])}"))
    out.append("<table width='100%' cellspacing='0' cellpadding='2'>" + "".join(f"<tr><td width='20%' style='color:#555'>{escape(a)}</td><td width='80%'>{escape(b)}</td></tr>" for a, b in facts if b) + "</table>")
    weak = "<h2>Health check</h2>" + "".join(f"<p><b>{escape(title)}.</b> {escape(why)} {escape(how)}</p>" for _, title, why, how in device["findings"]) if health and device["findings"] else ""
    if not device["ports"]: return "".join(out) + weak
    colors = {str(n): TINTS[i % len(TINTS)] for i, n in enumerate(sorted(n for n in vlans if n != 1))} | {"T": "#d5dadd"}
    out.append("<h2>Port map</h2>" + port_map(device, colors))
    out.append("<h2>VLANs</h2>" + table(("VLAN", "Name", "Ports"), [(n, name, ", ".join(short(p["name"]) for p in device["ports"] if p["config"]["mode"] != "trunk" and n in (p["config"]["access_vlan"], p["config"].get("voice_vlan")) and p["vlan"] not in ("trunk", "routed"))) for n, name in sorted(vlans.items()) if not 1002 <= n <= 1005], (10, 25, 65)))
    if device["bundles"]: out.append("<h2>Bundles</h2>" + table(("Bundle", "Ports", "State"), [(b["name"], ", ".join(short(n) for n in b["ports"]), STATES.get(b["status"], b["status"])) for b in device["bundles"]]))
    lines = [(short(p["name"]), p["config"]["description"], carries(p, vlans), STATES.get(p["status"], p["status"].capitalize()) + (f": {explain(p['stopped'])}" if p["stopped"] else ""), leads_to(p)) for p in device["ports"]]
    out.append("<h2>Ports</h2>" + table(("Port", "Description", "VLAN", "State", "Leads to"), lines, (13, 24, 25, 13, 25)))
    return "".join(out) + weak


def build(title, network, records, history, sections, picture=""):
    """HTML that both a browser and Qt's printer understand. picture is a data: address; history holds (stamp, device, status, folder)."""
    e = escape
    out = [f"<html><head><meta charset='utf-8'><title>{e(title)}</title>{STYLE}</head><body><h1>{e(title)}</h1>"
           f"<p>Network binder, made on {when(now())} by Network Provisioning Studio.</p>"]
    if "diagram" in sections and picture: out.append(f"<h2>Diagram</h2><p>{picture}</p>")
    if network.nodes: out.append("<h2>Devices</h2>" + table(COLUMNS, rows(network), (15, 12, 14, 14, 8, 25, 12)))
    if network.subnets: out.append("<h2>Address plan</h2>" + table(("VLAN", "Name", "Network"), [(s.vlan, s.name, s.network) for s in network.subnets]))
    if not network.nodes and not records: out.append("<p>Nothing has been read yet. Connect to a device first.</p>")
    if "ports" in sections or "health" in sections:
        out += [device_pages(r if "ports" in sections else r | {"ports": []}, "health" in sections) for r in records]
    if "labels" in sections and (found := cables(network, records)):
        out.append("<h1 style='page-break-before:always'>Cable labels</h1><p>Cut them out and fix one to each end of the cable. The first line is the end it belongs to.</p>")
        ends = [end for a, ap, b, bp in found for end in ([(a, ap, b, bp)] + [(b, bp, a, ap)] * bool(bp))]
        cell = lambda x: f"<td width='33%' style='padding:6px'><b>{e(x[0])} {e(x[1])}</b><br><span style='font-size:8pt'>to {e(x[2])} {e(x[3])}</span></td>"
        lines = [ends[i:i + 3] for i in range(0, len(ends), 3)]
        out.append("<table width='100%' border='1' cellspacing='0' cellpadding='6' style='border-collapse:collapse; border-color:#999'>" + "".join("<tr>" + "".join(map(cell, line)) + "<td></td>" * (3 - len(line)) + "</tr>" for line in lines) + "</table>")
    if "history" in sections:
        names = {r["name"] for r in records}
        lines = [(stamp, device, status, folder) for stamp, device, status, folder in history if device in names]
        out.append("<h1 style='page-break-before:always'>Change history</h1><p>Changes made with this app, newest first. Changes made any other way are not listed.</p>")
        out.append(table(("When", "Device", "What changed"), [(when(s), d, " ".join(describe(folder, status))) for s, d, status, folder in lines], (18, 20, 62)) if lines else "<p>No changes yet.</p>")
    return "".join(out) + "</body></html>"

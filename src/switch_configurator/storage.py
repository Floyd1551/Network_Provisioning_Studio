import copy
import json
from pathlib import Path
import sqlite3
from datetime import datetime, timezone
import uuid
from contextlib import contextmanager
from .bundles import touched


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS profiles (name TEXT PRIMARY KEY, patch TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS history (id TEXT PRIMARY KEY, date TEXT, device TEXT, status TEXT, path TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS records (device TEXT, model TEXT, date TEXT, data TEXT NOT NULL, PRIMARY KEY (device, model))")
            db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.root / "history.sqlite3")
        try:
            with connection: yield connection
        finally:
            connection.close()

    def profiles(self):
        with self.db() as db: return {name: json.loads(patch) for name, patch in db.execute("SELECT name,patch FROM profiles")}

    def save_profile(self, name, patch):
        with self.db() as db: db.execute("INSERT OR REPLACE INTO profiles VALUES (?,?)", (name, json.dumps(patch)))

    def setting(self, key, default=None):
        with self.db() as db: row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key, value):
        with self.db() as db: db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))

    def remember(self, record):
        """Keep what was last read from a device, for the binder. It holds no configuration text."""
        with self.db() as db: row = db.execute("SELECT data FROM records WHERE device=? AND model=?", (record["name"], record["model"])).fetchone()
        old = json.loads(row[0]) if row else {}
        # Another switch now has this name: a replacement. The old one's settings may still be needed.
        if old.get("serials") and record.get("serials") and not set(old["serials"]) & set(record["serials"]): self.set_setting("former", ([old] + [r for r in self.setting("former", []) if r["serials"] != old["serials"]])[:20])
        with self.db() as db: db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?,?)", (record["name"], record["model"], record["date"], json.dumps(record)))

    def records(self):
        with self.db() as db: return [json.loads(data) for data, in db.execute("SELECT data FROM records ORDER BY device COLLATE NOCASE, model")]

    def forget(self, name, model):
        with self.db() as db: db.execute("DELETE FROM records WHERE device=? AND model=?", (name, model))

    def begin(self, device, changes, commands):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        ident = stamp + "-" + uuid.uuid4().hex[:8]
        path = self.root / "backups" / ident
        path.mkdir(parents=True)
        (path / "before.cfg").write_text(device.running, encoding="utf-8")
        (path / "commands.txt").write_text("\n".join(commands), encoding="utf-8")
        intent = {"driver": device.driver_id, "platform": device.platform, "hostname": device.hostname, "model": getattr(device, "model", ""), "ports": changes.ports, "vlans": changes.vlans, "removed": changes.removed, "bundles": changes.bundles, "system": changes.system}
        if changes.bundles: intent["members"] = touched(device, changes)
        if hasattr(device, "ports"): intent["before"] = self.settings(device, intent)
        (path / "intent.json").write_text(json.dumps(intent, indent=2), encoding="utf-8")
        with self.db() as db: db.execute("INSERT INTO history VALUES (?,?,?,?,?)", (ident, stamp, device.hostname, "applying", str(path)))
        return path

    def finish(self, path, status, transcript, after=None):
        (path / "transcript.txt").write_text(transcript, encoding="utf-8")
        if after is not None:
            (path / "after.cfg").write_text(after.running, encoding="utf-8")
            intent = json.loads((path / "intent.json").read_text(encoding="utf-8")) if (path / "intent.json").exists() else {}
            if "before" in intent and hasattr(after, "ports"):
                (path / "intent.json").write_text(json.dumps(intent | {"after": self.settings(after, intent), "hostname_after": after.hostname}, indent=2), encoding="utf-8")
        with self.db() as db: db.execute("UPDATE history SET status=? WHERE id=?", (status, path.name))

    @staticmethod
    def settings(device, intent):
        """The settings of everything a change touches, kept so that the change can be undone."""
        numbers = sorted({int(n) for n in intent["vlans"]} | set(intent["removed"]))
        return {"ports": {name: copy.deepcopy(device.ports[name].config) for name in dict.fromkeys([*intent["ports"], *intent.get("members", ())]) if name in device.ports}, "vlans": {str(n): device.vlans.get(n) for n in numbers},
                "bundles": {str(n): dict(ports=list(b.ports), protocol=b.protocol, **b.config) if (b := device.bundles.get(int(n))) else None for n in intent.get("bundles", ())},
                "system": {key: device.system.get(key) for key in intent.get("system", ())}}

    def standing(self, device, normalize):
        """("trial", folder) when the latest change runs but was not written to memory, ("kept", "") when it was, else ("", "")."""
        def matches(path, name): return normalize((Path(path) / name).read_text(encoding="utf-8")) == normalize(device.running)
        for _, hostname, status, path in self.history():
            try:
                intent = json.loads((Path(path) / "intent.json").read_text(encoding="utf-8"))
                if device.hostname not in (hostname, intent.get("hostname_after")): continue  # first-time setup renames it
                if intent.get("driver") != device.driver_id or intent.get("model", device.model) not in ("", device.model): continue
                if status == "saved to startup": return ("kept", "") if matches(path, "before.cfg") else ("", "")
                if not status.startswith("verified"): continue
                return ("trial", path) if matches(path, "after.cfg") else ("", "")
            except (OSError, ValueError): continue
        return "", ""

    def history(self, limit=100):
        with self.db() as db: return db.execute("SELECT date,device,status,path FROM history ORDER BY date DESC, rowid DESC LIMIT ?", (limit,)).fetchall()

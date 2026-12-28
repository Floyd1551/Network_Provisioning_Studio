"""Named logins the user chose to remember. Secrets live only in Windows Credential Manager."""
from dataclasses import dataclass
import uuid
from .inventory import WindowsVault
from .transport import Login


@dataclass
class SavedLogin:
    id: str
    name: str
    username: str
    hostname: str


class LoginBook:
    def __init__(self, store, vault=None):
        self.store, self.vault = store, vault
        with store.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS logins (id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, username TEXT NOT NULL, hostname TEXT NOT NULL)")

    def secure_store(self):
        if self.vault is None: self.vault = WindowsVault()
        return self.vault

    def all(self):
        with self.store.db() as db: return [SavedLogin(*row) for row in db.execute("SELECT id,name,username,hostname FROM logins ORDER BY name")]

    def save(self, name, login, hostname=""):
        ident = next((saved.id for saved in self.all() if saved.name == name), None) or str(uuid.uuid4())
        self.secure_store().save(ident, login.username, login.password, login.secret)
        with self.store.db() as db: db.execute("INSERT OR REPLACE INTO logins VALUES (?,?,?,?)", (ident, name, login.username, hostname))
        return ident

    def read(self, ident):
        data = self.secure_store().read(ident)
        if data is None: raise ValueError("That login is no longer in Windows Credential Manager.")
        return Login(data["username"] or "", data["password"], data["secret"])

    def suggest(self, hostname):
        """Preselect only; the user still confirms before anything is sent."""
        return next((saved.id for saved in self.all() if hostname and saved.hostname == hostname), None)

    def remove(self, ident):
        self.secure_store().delete(ident)
        with self.store.db() as db: db.execute("DELETE FROM logins WHERE id=?", (ident,))

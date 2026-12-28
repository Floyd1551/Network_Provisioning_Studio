import tempfile
import unittest
from pathlib import Path
from switch_configurator.logins import LoginBook
from switch_configurator.storage import Store
from switch_configurator.transport import Login
from test_inventory import MemoryVault


class LoginBookTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.root, self.vault = Path(folder.name), MemoryVault()
        self.book = LoginBook(Store(self.root), self.vault)

    def test_secrets_only_in_vault(self):
        ident = self.book.save("Home lab", Login("admin", "s3cret-pw", "s3cret-en"), "SW-01")
        login = self.book.read(ident)
        self.assertEqual((login.username, login.password, login.secret), ("admin", "s3cret-pw", "s3cret-en"))
        self.assertNotIn(b"s3cret", (self.root / "history.sqlite3").read_bytes())
        self.assertNotIn("s3cret", repr(login))

    def test_suggestion_only_for_known_hostname(self):
        ident = self.book.save("Home lab", Login("admin", "pw"), "SW-01")
        self.assertEqual(self.book.suggest("SW-01"), ident)
        self.assertIsNone(self.book.suggest("SW-02")); self.assertIsNone(self.book.suggest(""))

    def test_same_name_replaces_and_remove_clears_vault(self):
        first = self.book.save("Home lab", Login("admin", "old"))
        self.assertEqual(self.book.save("Home lab", Login("admin", "new")), first)
        self.assertEqual(self.book.read(first).password, "new")
        self.book.remove(first)
        self.assertEqual((self.book.all(), self.vault.values), ([], {}))

    def test_settings_persist(self):
        store = Store(self.root)
        self.assertEqual(store.setting("ignored", []), [])
        store.set_setting("ignored", ["a"])
        self.assertEqual(Store(self.root).setting("ignored", []), ["a"])


if __name__ == "__main__": unittest.main()

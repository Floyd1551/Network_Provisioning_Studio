import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import threading
import time
import unittest
from PySide6.QtWidgets import QApplication, QWidget
from switch_configurator.login_ui import LoginBroker
from switch_configurator.logins import LoginBook
from switch_configurator.storage import Store
from switch_configurator.transport import Login, LoginRequest
from test_inventory import MemoryVault


class LoginFormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.vault = MemoryVault()
        self.book = LoginBook(Store(folder.name), self.vault)
        self.parent = QWidget(); self.broker = LoginBroker(self.parent, self.book)

    def ask(self, request, act, cancelled=lambda: False):
        answers = []
        thread = threading.Thread(target=lambda: answers.append(self.broker.ask(request, cancelled)))
        thread.start()
        end, acted = time.monotonic() + 4, False
        while thread.is_alive() and time.monotonic() < end:
            self.app.processEvents()
            if self.broker.dialog and not acted: acted = True; act(self.broker.dialog)
            time.sleep(0.005)
        self.assertFalse(thread.is_alive())
        return answers[0]

    def fill(self, dialog, remember=""):
        dialog.username.setText("admin"); dialog.password.setText("pw"); dialog.secret.setText("en")
        dialog.remember.setChecked(bool(remember)); dialog.name.setText(remember)
        dialog.accept()

    def test_typed_login_is_returned_and_not_saved(self):
        login = self.ask(LoginRequest("login", "SW", True), self.fill)
        self.assertEqual((login.username, login.password, login.secret), ("admin", "pw", "en"))
        self.broker.connected("SW"); self.assertEqual(self.book.all(), [])

    def test_remembered_only_after_it_worked(self):
        self.ask(LoginRequest("login", "", True), lambda d: self.fill(d, "Home lab"))
        self.assertEqual(self.book.all(), [])
        self.broker.connected("SW-01")
        self.assertEqual([(s.name, s.hostname) for s in self.book.all()], [("Home lab", "SW-01")])

    def test_saved_login_is_used_only_when_confirmed(self):
        ident = self.book.save("Home lab", Login("admin", "saved-pw", "en"), "SW-01")
        def confirm(dialog):
            self.assertEqual(dialog.saved.currentData(), ident)
            dialog.accept()
        self.assertEqual(self.ask(LoginRequest("login", "SW-01", True), confirm).password, "saved-pw")
        def other(dialog):
            self.assertIsNone(dialog.saved.currentData()); self.assertEqual(dialog.password.text(), "")
            dialog.reject()
        self.broker.reset()
        self.assertIsNone(self.ask(LoginRequest("login", "SW-02", True), other))

    def test_enable_form_asks_only_for_enable_password(self):
        def act(dialog):
            self.assertTrue(dialog.password.isHidden()); self.assertFalse(dialog.secret.isHidden())
            dialog.secret.setText("en"); dialog.accept()
        self.assertEqual(self.ask(LoginRequest("enable", "SW"), act).secret, "en")

    def test_unplugging_closes_the_form(self):
        gone = threading.Event()
        self.assertIsNone(self.ask(LoginRequest("login", "", True), lambda d: gone.set(), gone.is_set))
        self.app.processEvents(); self.assertIsNone(self.broker.dialog)


if __name__ == "__main__": unittest.main()

"""Asks the user for a login on the GUI thread while the connection waits on its worker thread."""
import threading
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout
from .transport import Login


class LoginDialog(QDialog):
    def __init__(self, request, book, last, remember, parent=None):
        super().__init__(parent)
        self.book, enable = book, request.kind == "enable"
        who = request.hostname or "The device"
        self.setWindowTitle("Enable password" if enable else "Device login")
        self.setMinimumWidth(430)
        layout = QVBoxLayout(self)
        title = QLabel(f"{who} needs its enable password" if enable else f"{who} is asking for a login")
        title.setObjectName("brand"); title.setWordWrap(True); layout.addWidget(title)
        self.error = QLabel(request.error); self.error.setWordWrap(True); self.error.setStyleSheet("color:#ff7a59")
        self.error.setVisible(bool(request.error)); layout.addWidget(self.error)
        form = QFormLayout(); layout.addLayout(form)
        self.saved = QComboBox(); self.saved.addItem("Type a login", None)
        for login in book.all(): self.saved.addItem(f"{login.name} ({login.username or 'no username'})", login.id)
        self.forget = QPushButton("Forget"); self.forget.clicked.connect(self.forget_saved)
        row = QHBoxLayout(); row.addWidget(self.saved, 1); row.addWidget(self.forget)
        form.addRow("Saved logins", row)
        self.username, self.password, self.secret = QLineEdit(), QLineEdit(), QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password); self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Username", self.username); form.addRow("Password", self.password); form.addRow("Enable password", self.secret)
        form.setRowVisible(self.username, request.asks_username and not enable); form.setRowVisible(self.password, not enable)
        self.secret.setPlaceholderText("Leave empty if it has none" if enable else "Optional; asked for later if needed")
        self.remember = QCheckBox("Remember this login if it works, as")
        self.name = QLineEdit(remember); self.name.setPlaceholderText("Name, such as Home lab")
        self.name.setEnabled(bool(remember)); self.remember.setChecked(bool(remember)); self.remember.toggled.connect(self.name.setEnabled)
        row = QHBoxLayout(); row.addWidget(self.remember); row.addWidget(self.name, 1); layout.addLayout(row)
        note = QLabel("Saved in Windows Credential Manager. Nothing is sent until you choose Log in." + (" If nobody knows the login of a used Cisco switch, cancel and choose Rescue a locked switch." if request.error else "")); note.setObjectName("muted"); note.setWordWrap(True); layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        go = buttons.addButton("Log in", QDialogButtonBox.ButtonRole.AcceptRole); go.setObjectName("primary"); go.setDefault(True)
        go.clicked.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.username.setText(last.username)
        if request.expired: self.password.setText(last.password); self.secret.setText(last.secret)
        self.saved.currentIndexChanged.connect(self.load_saved)
        if not request.error: self.saved.setCurrentIndex(max(0, self.saved.findData(book.suggest(request.hostname))))
        self.forget.setEnabled(self.saved.currentData() is not None)
        first = self.secret if enable else self.username if request.asks_username and not self.username.text() else self.password
        first.setFocus()

    def load_saved(self):
        ident = self.saved.currentData()
        self.forget.setEnabled(ident is not None)
        login = Login()
        if ident is not None:
            try: login = self.book.read(ident)
            except Exception as error: self.error.setText(str(error)); self.error.show()
        self.username.setText(login.username); self.password.setText(login.password); self.secret.setText(login.secret)
        name = next((saved.name for saved in self.book.all() if saved.id == ident), "")
        self.name.setText(name); self.remember.setChecked(bool(name))

    def forget_saved(self):
        try: self.book.remove(self.saved.currentData())
        except Exception as error: self.error.setText(str(error)); self.error.show(); return
        self.saved.removeItem(self.saved.currentIndex())

    def accept(self):
        if self.remember.isChecked() and not self.name.text().strip():
            self.error.setText("Name the login, or clear Remember."); self.error.show(); return
        super().accept()

    def login(self): return Login(self.username.text(), self.password.text(), self.secret.text())
    def remember_name(self): return self.name.text().strip() if self.remember.isChecked() else ""


class LoginBroker(QObject):
    requested, dismissed = Signal(object), Signal()

    def __init__(self, parent, book):
        super().__init__(parent)
        self.book, self.dialog = book, None
        self.requested.connect(self._show, Qt.ConnectionType.QueuedConnection)
        self.dismissed.connect(self.dismiss, Qt.ConnectionType.QueuedConnection)
        self.reset()

    def reset(self): self.last, self.remember, self.used = Login(), "", False

    def ask(self, request, cancelled):
        """Worker thread: block until the user answers or the attempt ends."""
        pending = {"request": request, "done": threading.Event(), "login": None, "cancelled": cancelled}
        self.requested.emit(pending)
        while not pending["done"].wait(0.05):
            if cancelled(): self.dismissed.emit(); return None
        return pending["login"]

    def _show(self, pending):
        if pending["cancelled"](): return
        request = pending["request"]
        if request.kind == "setup": self._ask_setup(pending); return
        dialog = self.dialog = LoginDialog(request, self.book, self.last, self.remember, self.parent())
        def finished(result):
            if self.dialog is dialog: self.dialog = None
            if result == QDialog.DialogCode.Accepted:
                answer = dialog.login()
                if request.kind == "enable": answer = Login(self.last.username, self.last.password, answer.secret)
                self.last, self.remember, self.used = answer, dialog.remember_name(), True
                pending["login"] = answer
            pending["done"].set(); dialog.deleteLater()
        dialog.finished.connect(finished)
        dialog.open()

    def _ask_setup(self, pending):
        from .dialogs import NewDeviceDialog
        dialog = self.dialog = NewDeviceDialog(self.parent())
        def finished(result):
            if self.dialog is dialog: self.dialog = None
            if result == QDialog.DialogCode.Accepted: pending["login"] = Login()
            pending["done"].set(); dialog.deleteLater()
        dialog.finished.connect(finished)
        dialog.open()

    def dismiss(self):
        if self.dialog: self.dialog.reject()

    def connected(self, hostname):
        """Save only now that the login has worked. Returns a problem to show, if any."""
        try:
            if self.used and self.remember: self.book.save(self.remember, self.last, hostname)
        except Exception as error: return f"The login worked but could not be saved: {error}"
        finally: self.reset()
        return ""

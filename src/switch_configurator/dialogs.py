"""Dialogs for reviewing a change, first-time setup and problem reports."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout)
from .first_setup import Answers, check
from .theme import fit


def words(text, name="", plain=True):
    widget = QLabel(text); widget.setWordWrap(True)
    if name: widget.setObjectName(name)
    if plain: widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


class ReviewDialog(QDialog):
    """Shows exactly what will be sent. Nothing is sent until the box is checked and Apply is chosen."""
    def __init__(self, target, commands, pages, note, warnings=(), parent=None, title="Review deployment"):
        super().__init__(parent)
        self.setWindowTitle(title); fit(self, 880, 730)
        layout = QVBoxLayout(self)
        layout.addWidget(words("Review the change", "brand")); layout.addWidget(words(target))
        if warnings:
            box = words("\n".join(warnings), "warning"); box.setAccessibleName("Warning"); layout.addWidget(box)
        layout.addWidget(words("A backup is taken first. If the device refuses a command, the rest is not sent, so part of the change may remain.\n" + note, "muted"))
        tabs = QTabWidget()
        for name, text in (("Exact commands", "\n".join(commands)), *pages):
            editor = QPlainTextEdit(text); editor.setReadOnly(True); editor.setFont(QFont("Consolas", 10)); tabs.addTab(editor, name)
        layout.addWidget(tabs)
        copy = QPushButton("Copy commands"); copy.clicked.connect(lambda: QApplication.clipboard().setText("\n".join(commands))); layout.addWidget(copy, 0, Qt.AlignmentFlag.AlignLeft)
        approve = QCheckBox("I read the warning. I still want to send these commands to this device." if warnings else "This is the right device, and I want to send these commands.")
        layout.addWidget(approve)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        apply = buttons.addButton("Apply and verify", QDialogButtonBox.ButtonRole.AcceptRole); apply.setObjectName("primary"); apply.setEnabled(False)
        approve.toggled.connect(apply.setEnabled); apply.clicked.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class SetupDialog(QDialog):
    def __init__(self, device, last=None, parent=None):
        super().__init__(parent)
        self.device = device
        self.setWindowTitle("First-time setup"); self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.addWidget(words("Set up this switch", "brand"))
        layout.addWidget(words("Give it a name, an address and a login. You see every command before it is sent."))
        form = QFormLayout(); layout.addLayout(form)
        def hint(text): form.addRow("", words(text, "muted"))
        self.name = QLineEdit(last.hostname if last else "" if device.hostname in ("Switch", "Router") else device.hostname); self.name.setPlaceholderText("Such as Office-SW1"); form.addRow("Name", self.name)
        self.username = QLineEdit(last.username if last else ""); form.addRow("Username", self.username)
        self.password, self.again = QLineEdit(), QLineEdit()
        for box in (self.password, self.again): box.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Password", self.password); form.addRow("Password again", self.again)
        hint("Keep these somewhere safe. The app does not store them.")
        self.how = QComboBox(); self.how.addItems(["Use this address", "Let my router choose (DHCP)"]); form.addRow("Address", self.how)
        self.address = QLineEdit(last.address if last else ""); self.address.setPlaceholderText("Such as 192.168.1.2/24"); form.addRow("", self.address)
        self.gateway = QLineEdit(last.gateway if last else ""); self.gateway.setPlaceholderText("Your router, such as 192.168.1.1. Optional"); form.addRow("Gateway", self.gateway)
        hint("Pick an address your router does not give to anything else. Most home networks end in /24.")
        self.vlan = QComboBox()
        for number, name in sorted(device.vlans.items()):
            if not 1002 <= number <= 1005: self.vlan.addItem(f"{number} {name}", number)
        form.addRow("VLAN", self.vlan); hint("VLAN 1 is right unless you have planned something else.")
        self.remote = QCheckBox("Allow logging in over the network with SSH"); self.remote.setChecked(True); form.addRow("", self.remote)
        self.domain = QLineEdit(last.domain if last else "lan"); form.addRow("Domain", self.domain); hint("SSH needs a domain name. Any name will do if you do not own one.")
        self.lock = QCheckBox("Also ask for this login on the console port"); form.addRow("", self.lock)
        if last:
            self.how.setCurrentIndex(0 if last.address else 1); self.vlan.setCurrentIndex(max(0, self.vlan.findData(last.vlan))); self.remote.setChecked(last.remote); self.lock.setChecked(last.lock_console)
        self.how.currentIndexChanged.connect(self.follow); self.remote.toggled.connect(self.domain.setEnabled); self.follow(); self.domain.setEnabled(self.remote.isChecked())
        self.error = words("", "error"); self.error.hide(); layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        go = buttons.addButton("Review commands…", QDialogButtonBox.ButtonRole.AcceptRole); go.setObjectName("primary"); go.setDefault(True)
        go.clicked.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.name.setFocus()

    def follow(self, _=None):
        for box in (self.address, self.gateway): box.setEnabled(self.how.currentIndex() == 0)

    def answers(self):
        fixed = self.how.currentIndex() == 0
        return Answers(self.name.text().strip(), self.username.text().strip(), self.password.text(), self.address.text().strip() if fixed else "", self.gateway.text().strip() if fixed else "",
                       self.vlan.currentData(), self.remote.isChecked(), self.domain.text().strip(), self.lock.isChecked())

    def accept(self):
        try:
            if self.password.text() != self.again.text(): raise ValueError("The two passwords are different.")
            if self.how.currentIndex() == 0 and not self.address.text().strip(): raise ValueError("Type an address, or let your router choose one.")
            check(self.answers(), self.device)
        except ValueError as error: self.error.setText(str(error)); self.error.show(); return
        super().accept()


class ReportDialog(QDialog):
    def __init__(self, compose, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Report a problem"); fit(self, 860, 680)
        layout = QVBoxLayout(self)
        layout.addWidget(words("Report a problem", "brand"))
        layout.addWidget(words("This text helps to find the fault. The app removed the passwords and keys it recognized, but device names, usernames and addresses are still in it. Read it and delete anything you do not want to share. The app sends nothing; you save a file and decide who gets it."))
        self.text = QPlainTextEdit(compose()); layout.addWidget(self.text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy = buttons.addButton("Copy text", QDialogButtonBox.ButtonRole.ActionRole); copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        save = buttons.addButton("Save report…", QDialogButtonBox.ButtonRole.ActionRole); save.setObjectName("primary"); save.clicked.connect(self.save)
        buttons.rejected.connect(self.reject); layout.addWidget(buttons)

    def save(self):
        name, _ = QFileDialog.getSaveFileName(self, "Save report", str(Path.home() / "network-studio-report.txt"), "Text files (*.txt)")
        if not name: return
        try: Path(name).write_text(self.text.toPlainText(), encoding="utf-8")
        except OSError as error: QMessageBox.warning(self, "Report not saved", str(error)); return
        self.accept()


class NewDeviceDialog(QDialog):
    """The switch itself asks this after it was erased. Only the user may answer it."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New or erased device"); self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.addWidget(words("This device has no configuration", "brand"))
        layout.addWidget(words("It is offering its own setup questions. Skip them to set it up here instead. Skipping changes nothing that is stored on the device."))
        buttons = QDialogButtonBox()
        go = buttons.addButton("Skip its questions", QDialogButtonBox.ButtonRole.AcceptRole); go.setObjectName("primary"); go.setDefault(True)
        no = buttons.addButton("Answer them myself", QDialogButtonBox.ButtonRole.RejectRole)
        go.clicked.connect(self.accept); no.clicked.connect(self.reject); layout.addWidget(buttons)

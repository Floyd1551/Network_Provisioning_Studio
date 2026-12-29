"""Walks someone through opening a second-hand Catalyst whose password nobody knows."""
from html import escape
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QRadioButton, QStackedWidget, QVBoxLayout, QWidget)
from .activity import Task
from .dialogs import ReviewDialog, words
from .rescue import GUIDES, Rescue
from .theme import CABLE, fit

STEPS = """<ol>
<li>Connect the console cable, and unplug the switch's <b>power cable</b>.</li>
<li>Press and hold the <b>Mode</b> button on the left of the front panel.</li>
<li>Keep holding it while you plug the power back in.</li>
<li>Keep holding for about 15 seconds. The SYST light blinks green, may turn amber for a moment, and then stays <b>steady green</b>.</li>
<li>Let go. This page moves on by itself.</li></ol>"""


class RescueDialog(QDialog):
    said = Signal(str)

    def __init__(self, ports, transport, parent=None):
        """ports is [(title, port)]; transport(port) opens nothing yet and returns the connection to use."""
        super().__init__(parent)
        self.make, self.task, self.rescue, self.closing, self.connect_to = transport, None, None, False, None
        self.setWindowTitle("Rescue a locked switch"); fit(self, 720, 640)
        column = QVBoxLayout(self); column.addWidget(words("Rescue a locked switch", "brand"))
        self.pages = QStackedWidget(); column.addWidget(self.pages, 1)

        page = QWidget(); box = QVBoxLayout(page); self.pages.addWidget(page)
        box.addWidget(words("For a used Cisco Catalyst 2960, 3560 or 3750 that asks for a password nobody knows. You need the console cable and must be able to reach the switch. The network behind it stops for about 15 minutes."))
        self.keep = QRadioButton("Keep its settings and add a new login"); self.fresh = QRadioButton("Start fresh, like a new switch"); self.keep.setChecked(True)
        self.kind = QButtonGroup(self); [self.kind.addButton(b) for b in (self.keep, self.fresh)]
        for button, text in ((self.keep, "For a switch that is still in use, or when you want to see how it was set up."), (self.fresh, "For a switch you bought. Its old settings are renamed, not deleted, so they stay in its storage.")): box.addWidget(button); box.addWidget(words(text, "muted"))
        row = QHBoxLayout(); box.addLayout(row); row.addWidget(QLabel("Console cable")); self.port = QComboBox(); [self.port.addItem(title, port) for title, port in ports]; row.addWidget(self.port, 1)
        box.addWidget(words("Not for a switch that is part of a stack. Take it out of the stack first, or follow Cisco's guide."))
        self.owner = QCheckBox("This switch is mine, or its owner asked me to do this."); box.addWidget(self.owner)
        links = words("For other equipment, follow the maker's guide: " + ", ".join(f"<a href='{url}' style='color:{CABLE}'>{escape(name)}</a>" for name, url in GUIDES) + ".", "muted", plain=False); links.setOpenExternalLinks(True); box.addWidget(links); box.addStretch()

        page = QWidget(); box = QVBoxLayout(page); self.pages.addWidget(page)
        self.heading = words("At the switch", "heading"); box.addWidget(self.heading); self.steps = words(STEPS, plain=False); box.addWidget(self.steps)
        self.progress = QProgressBar(); self.progress.setRange(0, 0); self.progress.setTextVisible(False); self.progress.setFixedHeight(6); box.addWidget(self.progress)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); box.addWidget(self.log, 1); self.said.connect(self.log.appendPlainText)

        page = QWidget(); box = QVBoxLayout(page); self.pages.addWidget(page)
        box.addWidget(words("Choose the new login", "heading"))
        box.addWidget(words("The switch is running without its settings. The next step loads them again and adds this login for the console and for remote access. Write it down. The app does not store it."))
        form = QFormLayout(); box.addLayout(form); self.username, self.password, self.again = QLineEdit(), QLineEdit(), QLineEdit()
        for w in (self.password, self.again): w.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Username", self.username); form.addRow("Password", self.password); form.addRow("Password again", self.again)
        self.error = words("", "warning"); self.error.hide(); box.addWidget(self.error); box.addStretch()

        page = QWidget(); box = QVBoxLayout(page); self.pages.addWidget(page)
        self.done_title, self.done_text = words("", "heading"), words(""); box.addWidget(self.done_title); box.addWidget(self.done_text); box.addStretch()

        row = QHBoxLayout(); column.addLayout(row); row.addStretch()
        self.cancel = QPushButton("Cancel"); self.cancel.clicked.connect(self.reject); row.addWidget(self.cancel)
        self.next = QPushButton("Start"); self.next.setObjectName("primary"); self.next.clicked.connect(self.go_on); row.addWidget(self.next)
        self.owner.toggled.connect(self.allow); self.allow()

    def allow(self, _=None): self.next.setEnabled(self.pages.currentIndex() != 0 or self.owner.isChecked() and self.port.count() > 0)

    def show_page(self, index, button=""):
        self.pages.setCurrentIndex(index); self.next.setVisible(bool(button)); self.next.setText(button); self.allow()

    def begin(self, operation, done):
        task = self.task = Task(operation)
        def finished(result, error):
            task.wait(); self.task = None
            if self.closing: self.shut(); super(RescueDialog, self).reject(); return
            if error is None: done(result)
            else: self.finish("The rescue stopped", str(error), False)
        task.done.connect(finished, Qt.ConnectionType.QueuedConnection); task.start()

    def go_on(self):
        page = self.pages.currentIndex()
        if page == 0:
            self.rescue = Rescue(self.make(self.port.currentData()), self.keep.isChecked(), self.said.emit)
            self.show_page(1); self.said.emit("Waiting for the switch…"); self.begin(self.rescue.wait, self.reached)
        elif page == 2: self.review()
        else: self.accept()

    def reached(self, state):
        if state == "disabled":
            sure = QMessageBox.warning(self, "This switch can only be erased", "Its owner turned password recovery off. The only way in is to let the switch erase its configuration and its VLAN list. That cannot be undone.\n\nErase them?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if sure != QMessageBox.StandardButton.Yes:
                self.rescue.refuse_erase(); self.finish("Nothing was changed", "The switch is starting normally, with its old password.", False); return
            self.work(lambda: (self.rescue.accept_erase(), self.rescue.start())); return
        self.work(self.rescue.start)

    def work(self, operation):
        self.heading.setText("You can let go of the button"); self.steps.setText("The app does the rest. Do not unplug the switch now."); self.begin(operation, self.opened)

    def opened(self, _):
        reason = self.rescue.cannot_restore()
        if not reason: self.show_page(2, "Review…"); self.username.setFocus(); return
        if self.rescue.keep: self.finish("The switch is open, without its old settings", reason + "\n\nConnect to it now, then choose First-time setup to give it a name, an address and a login.", True)
        else: self.finish("The switch is open", reason + "\n\nConnect to it now, then choose First-time setup to give it a name, an address and a login.", True)

    def review(self):
        try:
            if self.password.text() != self.again.text(): raise ValueError("The two passwords are not the same.")
            plan = self.rescue.plan(self.username.text().strip(), self.password.text())
        except ValueError as error: self.error.setText(str(error)); self.error.show(); return
        self.error.hide()
        note = f"The last command writes the settings to memory. The untouched original stays on the switch as {self.rescue.saved_as}; it still contains the old passwords."
        if ReviewDialog(f"{self.rescue.hostname()}, over the console cable", plan.shown, (), note, ["From now on the console and remote access ask for the new login."], self, "Review the rescue").exec() != QDialog.DialogCode.Accepted: return
        self.show_page(1); self.heading.setText("Loading the old settings"); self.steps.setText("Do not unplug the switch now.")
        self.begin(lambda: self.rescue.restore(plan), lambda _: self.finish("The switch is yours again", f"{self.rescue.hostname()} has its old settings and your new login, and they are written to memory. Connect to it to look around, and run the health check. SSH may need to be set up again.", True))

    def finish(self, title, text, connect):
        self.shut(); self.done_title.setText(title); self.done_text.setText(text)
        self.connect_to = self.port.currentData() if connect else None
        self.cancel.setText("Close"); self.show_page(3, "Connect" if connect else "")

    def shut(self):
        if self.rescue: self.rescue.transport.close()

    def reject(self):
        if self.task is None:
            if self.pages.currentIndex() == 2 and QMessageBox.question(self, "Stop here?", f"The switch is running without its old settings. They stay on the switch as {self.rescue.saved_as}. Stop here?") != QMessageBox.StandardButton.Yes: return
            self.connect_to = None; self.shut(); super().reject(); return
        if self.heading.text() != "At the switch" and QMessageBox.question(self, "Stop the rescue?", "The switch is in the middle of a step. If you stop now, unplug its power and plug it in again afterwards. Its old settings are still in its storage. Stop?") != QMessageBox.StandardButton.Yes: return
        if self.task is None: self.reject(); return
        self.closing = True; self.cancel.setEnabled(False); self.rescue.transport.cancel()

    def closeEvent(self, event):
        event.ignore(); self.reject()

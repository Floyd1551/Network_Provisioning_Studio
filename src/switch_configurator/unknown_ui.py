"""What to do with a device the app does not know: collect its details, or use it as a terminal."""
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QPlainTextEdit, QVBoxLayout
from . import survey
from .activity import Task
from .dialogs import words
from .theme import fit


class UnknownDialog(QDialog):
    """exec() returns TERMINAL when the user wants the live terminal."""
    TERMINAL = 2
    progress = Signal(str)

    def __init__(self, message, looks_like, transport, parent=None):
        super().__init__(parent)
        self.transport, self.task = transport, None
        self.setWindowTitle("Device not supported yet"); self.resize(720, 240)
        layout = QVBoxLayout(self)
        layout.addWidget(words(f"This looks like {'an' if looks_like[0] in 'AE' else 'a'} {looks_like}" if looks_like else "The app does not know this device yet", "brand"))
        layout.addWidget(words(message))
        self.note = words("You can help add it. The app can ask the device about a dozen read-only questions, such as its version, ports and configuration. It takes a minute or two and changes nothing on the device."); layout.addWidget(self.note)
        self.text = QPlainTextEdit(); self.text.setFont(QFont("Consolas", 10)); self.text.hide(); layout.addWidget(self.text, 1)
        self.state = words("", "muted"); layout.addWidget(self.state); layout.addStretch()
        buttons = QDialogButtonBox(); role = QDialogButtonBox.ButtonRole
        self.collect = buttons.addButton("Collect details", role.ActionRole); self.collect.setObjectName("primary"); self.collect.clicked.connect(self.start)
        self.copy = buttons.addButton("Copy text", role.ActionRole); self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        self.save = buttons.addButton("Save details…", role.ActionRole); self.save.setObjectName("primary"); self.save.clicked.connect(self.save_text)
        self.terminal = buttons.addButton("Open live terminal", role.ActionRole); self.terminal.clicked.connect(lambda: self.done(self.TERMINAL))
        self.shut = buttons.addButton("Close", role.RejectRole); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.copy.hide(); self.save.hide()
        self.progress.connect(self.state.setText)

    def start(self):
        self.collect.setEnabled(False); self.terminal.setEnabled(False); self.shut.setText("Stop")
        self.state.setText("Opening the console…")
        self.task = Task(lambda: survey.collect(self.transport, self.progress.emit))
        self.task.done.connect(self.collected, Qt.ConnectionType.QueuedConnection); self.task.start()

    def collected(self, answers, error):
        self.task.wait(); self.task = None
        self.terminal.setEnabled(True); self.shut.setText("Close")
        if self.transport.stopped.is_set(): super().reject(); return
        if error: self.state.setText(f"The details could not be collected. {error}"); return
        self.collect.hide(); self.copy.show(); self.save.show(); self.text.show(); fit(self, 900, 700)
        self.note.setText("Read this before you share it. The app hid the passwords and keys it recognized, but it does not know this brand, so it may have missed some. Device names, usernames and addresses are still in it. "
                          "Type the exact model from the label at the top. The app sends nothing; you save a file and decide who gets it.")
        self.text.setPlainText(survey.compose(answers, self.transport.baud))
        self.state.setText("Finished. Nothing on the device was changed." if answers[-1][0] != "(stopped)" else "Stopped early: " + answers[-1][1])

    def reject(self):
        if self.task: self.transport.cancel(); self.state.setText("Stopping…"); return  # collected() closes the dialog
        super().reject()

    def save_text(self):
        name, _ = QFileDialog.getSaveFileName(self, "Save details", str(Path.home() / "unknown-device.txt"), "Text files (*.txt)")
        if not name: return
        try: Path(name).write_text(self.text.toPlainText(), encoding="utf-8")
        except OSError as error: QMessageBox.warning(self, "Details not saved", str(error)); return
        self.state.setText("Saved to " + name)

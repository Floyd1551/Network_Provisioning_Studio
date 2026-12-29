"""Persistent operation feedback; only explicit stage messages reach this display."""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QProgressBar
from PySide6.QtCore import QThread, Signal
from .autoconnect import describe
from .cables import bad_cables


class Activity(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        self.text = QLabel('Ready.'); self.text.setWordWrap(True)
        self.bar = QProgressBar(); self.bar.setRange(0, 0); self.bar.setTextVisible(False)
        self.bar.setMaximumHeight(6); self.bar.hide()
        layout.addWidget(self.text); layout.addWidget(self.bar)
        self.active = False

    def begin(self, message):
        self.active = True; self.text.setText(message); self.bar.show()

    def stage(self, message):
        if self.active and message.startswith('[stage] '): self.text.setText(message[8:])

    def end(self, message=None):
        if self.active or message is not None:
            self.text.setText(message or 'Operation completed.'); self.active = False
        self.bar.hide()


class PortScan(QThread):
    found = Signal(object)
    unusable = Signal(object)  # cables Windows sees but cannot use
    failed = Signal(str)
    def run(self):
        try:
            from serial.tools.list_ports import comports
            self.unusable.emit(bad_cables())
            self.found.emit([describe(p) for p in comports()])
        except Exception as error: self.failed.emit(str(error))


class Task(QThread):
    """Background work that must not block the controls. done(result, error)."""
    done = Signal(object, object)
    def __init__(self, operation):
        super().__init__(); self.operation = operation
    def run(self):
        try: self.done.emit(self.operation(), None)
        except Exception as error: self.done.emit(None, error)

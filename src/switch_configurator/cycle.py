"""The strip under the ports: what is staged, what is running, and what survives a reboot."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from .theme import CABLE, LINE, RAISED


class ChangeStrip(QWidget):
    def __init__(self, staged, running, saved):
        super().__init__()
        self.setObjectName("strip"); self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(0)
        self.steps, self.notes = [], []
        for index, (title, buttons) in enumerate((("1. Staged", staged), ("2. Running", running), ("3. In memory", saved))):
            step = QWidget(); step.setObjectName("step"); step.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            column = QVBoxLayout(step); column.setContentsMargins(14, 8, 14, 10); column.setSpacing(4)
            head = QLabel(title); head.setObjectName("heading"); column.addWidget(head)
            note = QLabel(); note.setObjectName("muted"); note.setWordWrap(True); note.setMinimumHeight(34); note.setAlignment(Qt.AlignmentFlag.AlignTop); column.addWidget(note)
            line = QHBoxLayout(); column.addLayout(line)
            for button in buttons: line.addWidget(button)
            line.addStretch()
            row.addWidget(step, 1); self.steps.append(step); self.notes.append(note)
        self.setStyleSheet(f"#step {{ background:{RAISED}; border-top:3px solid {LINE}; border-right:1px solid {LINE}; }} #step[here='true'] {{ border-top:3px solid {CABLE}; }}")

    def show_state(self, staged, trial, kept, savable, connected=True):
        """staged is the text for step 1; trial and kept say whether the last change is only running, or written to memory."""
        self.notes[0].setText(staged)
        if not savable:
            self.notes[1].setText("Applied changes take effect at once."); self.notes[2].setText("This device keeps applied changes by itself.")
        else:
            self.notes[1].setText("Your last change is on trial. A reboot undoes it. Check that everything works." if trial else "The device is using these settings now.")
            self.notes[2].setText("Written to memory. These settings survive a reboot." if kept else "Happy with the result? Write it to memory so it survives a reboot." if trial else "What the device loads after a reboot.")
        waiting = staged != "No changes waiting"
        here = -1 if not connected else 0 if waiting else 1 if trial and savable else 2 if kept else -1
        for index, step in enumerate(self.steps):
            step.setProperty("here", index == here); step.style().unpolish(step); step.style().polish(step)

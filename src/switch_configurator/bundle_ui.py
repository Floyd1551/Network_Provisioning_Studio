"""The dialog that bundles ports, changes a bundle, or takes one apart."""
import copy
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget
from .bundles import VLAN_KEYS, carried, wanted
from .dialogs import words
from .theme import fit
from .vendors import get_driver


class BundleEditor(QDialog):
    def __init__(self, device, number, names, changes, parent=None):
        super().__init__(parent)
        self.device, self.number, self.changes, self.result_changes = device, number, changes, None
        self.old, staged = device.bundles.get(number), changes.bundles.get(number, {})
        members, config = wanted(device, number, staged)
        if not self.old and not staged:  # start from what the ports carry now
            first = device.ports[names[0]].config
            config = {key: first[key] for key in VLAN_KEYS}
        self.setWindowTitle("Edit bundle" if self.old else "Bundle ports"); fit(self, 560, 620)
        layout = QVBoxLayout(self)
        layout.addWidget(words(self.old.name if self.old else "Bundle these ports", "brand"))
        layout.addWidget(words("The ports work as one link to the same device, such as another switch or a server. If one cable fails, the others carry on. "
                               "The device at the other end needs the same setup, using LACP." if not self.old or self.old.protocol in ("active", "passive") else
                               f"This bundle uses the mode {self.old.protocol}, not LACP. That stays as it is."))
        box, column = QWidget(), QVBoxLayout()
        box.setLayout(column); self.boxes = {}
        for name in dict.fromkeys([*members, *names]):
            check = QCheckBox(name + (f"  {device.ports[name].config['description']}" if device.ports[name].config["description"] else ""))
            check.setChecked(True); self.boxes[name] = check; column.addWidget(check)
        column.addStretch()
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(box); layout.addWidget(scroll, 1)
        form = QFormLayout(); layout.addLayout(form)
        self.mode = QComboBox(); self.mode.addItem("Access: one VLAN", "access"); self.mode.addItem("Trunk: several VLANs", "trunk")
        self.mode.setCurrentIndex(1 if config["mode"] == "trunk" else 0)
        self.access, self.native, self.allowed = (QLineEdit(str(config[key])) for key in ("access_vlan", "native_vlan", "allowed_vlans"))
        for text, field in (("Mode", self.mode), ("VLAN", self.access), ("Native VLAN", self.native), ("Allowed VLANs", self.allowed)): form.addRow(text, field)
        def shown():
            trunk = self.mode.currentData() == "trunk"
            for field, visible in ((self.access, not trunk), (self.native, trunk), (self.allowed, trunk)): form.setRowVisible(field, visible)
        self.mode.currentIndexChanged.connect(shown); shown()
        self.error = words("", "warning"); self.error.hide(); layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.stage = buttons.addButton("Stage changes", QDialogButtonBox.ButtonRole.AcceptRole); self.stage.setObjectName("primary")
        self.stage.clicked.connect(lambda: self.finish(self.patch)); buttons.rejected.connect(self.reject)
        if self.old or staged:
            self.split = QPushButton("Take apart…" if self.old else "Discard this bundle")
            self.split.clicked.connect(lambda: self.finish(lambda: {"ports": []} if self.old else {}))
            buttons.addButton(self.split, QDialogButtonBox.ButtonRole.DestructiveRole)
        if self.old and not self.old.manageable:
            self.stage.setEnabled(False); self.split.setEnabled(False)
            self.error.setText("This bundle is routed or has settings this app does not cover, so it can only be viewed."); self.error.show()
        layout.addWidget(buttons)

    def patch(self):
        ports = [name for name, check in self.boxes.items() if check.isChecked()]
        if not ports: raise ValueError("Choose at least one port, or take the bundle apart.")
        try: config = carried(dict(mode=self.mode.currentData(), access_vlan=int(self.access.text()), native_vlan=int(self.native.text()), allowed_vlans=self.allowed.text().replace(" ", "")))
        except ValueError: raise ValueError("VLANs are numbers, such as 10.") from None
        if not self.old: return {"ports": ports, **config}
        patch = {"ports": ports} if set(ports) != set(self.old.ports) else {}
        return patch | {key: value for key, value in config.items() if value != self.old.config[key]}

    def finish(self, build):
        """Stage it, or say what is wrong and stay open."""
        candidate = copy.deepcopy(self.changes)
        try:
            patch = build()
            candidate.bundles.pop(self.number, None)
            if patch: candidate.bundles[self.number] = patch
            if candidate: get_driver(self.device.driver_id).commands(candidate, self.device)
        except ValueError as error: self.error.setText(str(error)); self.error.show(); return
        self.result_changes = candidate
        self.accept()

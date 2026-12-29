"""The network plan page: a diagram that fills itself in from connected devices and can be edited by hand."""
import csv
import math
import re
from pathlib import Path
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGraphicsItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from .chrome import EmptyTree, RailButton
from .dialogs import words
from .theme import CABLE, FIELD, MUTED, RAISED, ROOM, TEXT, face, text_font
from .topology import COLUMNS, KINDS, Link, Network, Node, Subnet, merge, place, problems, rows, suggest_address, suggest_network, tidy

CARD = QRectF(-95, -36, 190, 72)
WIRE = "#9aa6ac"


def local_networks():
    """This computer's own addresses, such as ("Ethernet", "192.168.1.20/24")."""
    from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
    found, flag = [], QNetworkInterface.InterfaceFlag
    for card in QNetworkInterface.allInterfaces():
        if not card.flags() & flag.IsUp or not card.flags() & flag.IsRunning or card.flags() & flag.IsLoopBack: continue
        found += [(card.humanReadableName(), f"{entry.ip().toString()}/{entry.prefixLength()}") for entry in card.addressEntries()
                  if entry.ip().protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol and not entry.ip().isLinkLocal()]
    return found


def draw_kind(p, kind):
    """A small icon on a 22 by 22 square."""
    line, box = p.drawLine, lambda x, y, w, h, r=2: p.drawRoundedRect(QRectF(x, y, w, h), r, r)
    if kind in ("switch", "router", "firewall"): getattr(RailButton, "draw_" + {"switch": "device"}.get(kind, kind))(None, p)
    elif kind == "internet":
        path = QPainterPath(QPointF(5, 18)); path.arcTo(QRectF(0, 9, 9, 9), 270, -180); path.arcTo(QRectF(4, 3, 12, 12), 170, -150); path.arcTo(QRectF(13, 9, 9, 9), 90, -180); path.closeSubpath(); p.drawPath(path)
    elif kind == "ap":
        p.drawEllipse(QRectF(9, 15, 4, 4))
        for size in (10, 18): p.drawArc(QRectF(11 - size / 2, 17 - size / 2, size, size), 45 * 16, 90 * 16)
    elif kind == "server":
        for y in (2, 12): box(3, y, 16, 8); line(6, y + 4, 9, y + 4)
    elif kind == "computer": box(1, 3, 20, 13); line(7, 20, 15, 20); line(11, 16, 11, 20)
    elif kind == "phone": box(6, 1, 10, 20); line(10, 17, 12, 17)
    elif kind == "printer": box(5, 1, 12, 6, 0); box(1, 7, 20, 9); box(5, 12, 12, 8, 0)
    elif kind == "camera": box(1, 6, 14, 10); p.drawPolygon([QPointF(15, 11), QPointF(21, 7), QPointF(21, 15)])
    elif kind == "power": p.drawPolyline([QPointF(13, 1), QPointF(5, 12), QPointF(11, 12), QPointF(9, 21), QPointF(17, 9), QPointF(11, 9), QPointF(13, 1)])
    else: box(3, 5, 16, 12)


class NodeItem(QGraphicsItem):
    def __init__(self, node, page):
        super().__init__()
        self.node, self.page, self.wires = node, page, []
        self.setFlags(self.GraphicsItemFlag.ItemIsMovable | self.GraphicsItemFlag.ItemIsSelectable | self.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setPos(node.x, node.y); self.setZValue(1); self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("\n".join(filter(None, (node.name, KINDS.get(node.kind, ""), node.model, node.address, node.notes, "" if node.found else "Planned, not found yet"))))

    def boundingRect(self): return CARD.adjusted(-2, -2, 2, 2)

    def paint(self, p, option, widget=None):
        node = self.node
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(CABLE), 2.5) if self.isSelected() else QPen(QColor("#6b777e"), 1.3) if node.found else QPen(QColor(MUTED), 1.3, Qt.PenStyle.DashLine))
        p.setBrush(QColor(RAISED if node.found else ROOM)); p.drawRoundedRect(CARD, 5, 5)
        p.save(); p.translate(-83, -11); p.setPen(QPen(QColor(CABLE if node.found else MUTED), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)); p.setBrush(Qt.BrushStyle.NoBrush); draw_kind(p, node.kind); p.restore()
        below = [text for text in (node.address or (KINDS.get(node.kind, "") if not node.model else ""), node.model, f"{node.phones} phone{'s' * (node.phones != 1)}" if node.phones else "") if text][:2]
        for index, (text, font, color) in enumerate([(node.name, face(11, True), TEXT)] + [(text, text_font(8), MUTED) for text in below]):
            p.setFont(font); p.setPen(QColor(color))
            y = -27 + index * 19 + (2 - len(below)) * 8
            p.drawText(QRectF(-52, y, 142, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, 142))

    def itemChange(self, change, value):
        if change == self.GraphicsItemChange.ItemPositionHasChanged:
            self.node.x, self.node.y = self.x(), self.y()
            for wire in self.wires: wire.follow()
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event); self.page.save()


class WireItem(QGraphicsItem):
    def __init__(self, link, a, b, offset):
        super().__init__()
        self.link, self.a, self.b, self.offset, self.path, self.labels = link, a, b, offset, QPainterPath(), []
        self.setFlag(self.GraphicsItemFlag.ItemIsSelectable); a.wires.append(self); b.wires.append(self); self.follow()

    def follow(self):
        self.prepareGeometryChange()
        a, b = self.a.pos(), self.b.pos()
        self.labels = []
        if abs(a.y() - b.y()) >= CARD.height() + 60:  # one above the other: down, across, down
            (top, out), (low, into) = sorted(((a, self.link.a_port), (b, self.link.b_port)), key=lambda end: end[0].y())
            x, start, end = low.x() + self.offset, top.y() + CARD.bottom(), low.y() + CARD.top(); turn = start + 22
            self.path = QPainterPath(QPointF(top.x() + self.offset, start))
            for point in (QPointF(top.x() + self.offset, turn), QPointF(x, turn), QPointF(x, end)): self.path.lineTo(point)
            self.labels = [(QPointF(x, turn + 14), out), (QPointF(x, end - 12), into)]
            return
        across = b - a; size = math.hypot(across.x(), across.y()) or 1; way = across / size
        side = QPointF(-way.y(), way.x()) * self.offset
        self.path = QPainterPath(a + side); self.path.lineTo(b + side)
        reach = min(CARD.width() / 2 / abs(way.x()) if way.x() else 1e9, CARD.height() / 2 / abs(way.y()) if way.y() else 1e9)
        # Between neighbors in a row there is no room beside the cable, so the labels go above and below it.
        lift = QPointF(0, 16) if size - 2 * reach < 160 else QPointF(0, 0)
        self.labels = [(a + side + way * (reach + 30) - lift, self.link.a_port), (b + side - way * (reach + 30) + lift, self.link.b_port)]

    def shape(self):
        wide = QPainterPathStroker(); wide.setWidth(14); return wide.createStroke(self.path)

    def boundingRect(self): return self.path.boundingRect().adjusted(-60, -20, 60, 20)

    def paint(self, p, option, widget=None):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(CABLE if self.isSelected() else WIRE if self.link.found else MUTED)
        p.setPen(QPen(color, 3 if self.isSelected() else 2, Qt.PenStyle.SolidLine if self.link.found else Qt.PenStyle.DashLine)); p.drawPath(self.path)
        p.setFont(text_font(8))
        for at, port in self.labels:
            if not port: continue
            text = re.sub(r"(?i)^([a-z]{2})[a-z-]*ethernet\s*", r"\1", port)
            box = QRectF(p.fontMetrics().boundingRect(text)); box.moveCenter(at); box.adjust(-3, 0, 3, 0)
            p.fillRect(box, QColor(FIELD)); p.setPen(QColor(TEXT)); p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class Canvas(QGraphicsView):
    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing); self.setDragMode(self.DragMode.RubberBandDrag); self.setAccessibleName("Network diagram")
        self.setStyleSheet(f"QGraphicsView {{ background:{FIELD}; border:none; }}")

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            step = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            if .2 < self.transform().m11() * step < 3: self.scale(step, step)
        else: super().wheelEvent(event)

    def fit(self):
        area = self.scene().itemsBoundingRect()
        if area.isEmpty(): return
        area.adjust(-40, -40, 40, 40); self.scene().setSceneRect(area.adjusted(-600, -400, 600, 400))
        self.resetTransform(); size = self.viewport().size(); scale = min(1.0, size.width() / area.width(), size.height() / area.height())
        self.scale(max(.2, scale), max(.2, scale)); self.centerOn(area.center())

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.scene().items(): return
        p = QPainter(self.viewport()); p.setPen(QColor(MUTED)); p.setFont(text_font(10))
        p.drawText(self.viewport().rect().adjusted(60, 20, -60, -20), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                   "Connect to a switch and it appears here with the devices plugged into it.\n\nTo plan something new, choose Add device. Planned devices have a dashed outline.")


class DeviceDialog(QDialog):
    def __init__(self, network, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add device"); self.setMinimumWidth(420); layout = QVBoxLayout(self); layout.addWidget(words("Add a device to the plan", "brand"))
        form = QFormLayout(); layout.addLayout(form)
        self.name, self.kind, self.model, self.address, self.to = QLineEdit(), QComboBox(), QLineEdit(), QLineEdit(), QComboBox()
        for ident, title in KINDS.items(): self.kind.addItem(title, ident)
        self.kind.setCurrentIndex(self.kind.findData("switch"))
        self.name.setPlaceholderText("Such as Office switch"); self.model.setPlaceholderText("Optional, such as WS-C3750X-48P")
        self.address.setPlaceholderText("Optional, such as 192.168.1.2/24")
        spare = next((address for subnet in network.subnets if (address := suggest_address(network, subnet.network))), "")
        if spare: self.address.setPlaceholderText(f"Optional. {spare} is free")
        self.to.addItem("Nothing yet", "")
        for node in network.nodes: self.to.addItem(node.name, node.id)
        for title, box in (("Name", self.name), ("Type", self.kind), ("Model", self.model), ("Address", self.address), ("Plugged into", self.to)): form.addRow(title, box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel); go = buttons.addButton("Add device", QDialogButtonBox.ButtonRole.AcceptRole); go.setObjectName("primary"); go.setDefault(True)
        go.clicked.connect(lambda: self.accept() if self.name.text().strip() else self.name.setFocus()); buttons.rejected.connect(self.reject); layout.addWidget(buttons)


class CableDialog(QDialog):
    def __init__(self, network, chosen, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Connect two devices"); self.setMinimumWidth(420); layout = QVBoxLayout(self); layout.addWidget(words("Connect two devices", "brand"))
        form = QFormLayout(); layout.addLayout(form); self.ends, self.ports = [], []
        for index, title in enumerate(("From", "To")):
            box, port = QComboBox(), QLineEdit(); port.setPlaceholderText("Port, optional")
            for node in network.nodes: box.addItem(node.name, node.id)
            box.setCurrentIndex(box.findData(chosen[index]) if index < len(chosen) else index)
            form.addRow(title, box); form.addRow("", port); self.ends.append(box); self.ports.append(port)
        self.error = words("", "error"); layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel); go = buttons.addButton("Connect", QDialogButtonBox.ButtonRole.AcceptRole); go.setObjectName("primary"); go.setDefault(True)
        go.clicked.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)

    def accept(self):
        if self.ends[0].currentData() == self.ends[1].currentData(): self.error.setText("Choose two different devices."); return
        super().accept()


class TopologyPage(QWidget):
    vlans_wanted = Signal(object)

    def __init__(self, store):
        super().__init__()
        self.store, self.items, self.filling = store, {}, False
        self.plans = {name: Network.from_dict(data) for name, data in store.setting("network_plans", {}).items()} or {"My network": Network()}
        self.name = store.setting("network_plan", "")
        if self.name not in self.plans: self.name = next(iter(self.plans))
        column = QVBoxLayout(self); column.setSpacing(10)
        def button(text, action, tip="", primary=False):
            widget = QPushButton(text); widget.clicked.connect(lambda: action()); widget.setToolTip(tip)
            if primary: widget.setObjectName("primary")
            return widget
        top = QHBoxLayout(); column.addLayout(top); top.addWidget(words("Network plan", "brand")); top.addStretch()
        self.auto = QCheckBox("Add devices I connect to"); self.auto.setChecked(store.setting("network_auto", True)); self.auto.toggled.connect(lambda on: store.set_setting("network_auto", on)); top.addWidget(self.auto)
        self.picker = QComboBox(); self.picker.setMinimumWidth(180); self.picker.setAccessibleName("Which network"); self.picker.activated.connect(lambda _: self.open(self.picker.currentText())); top.addWidget(self.picker)
        for widget in (button("New…", self.new), button("Rename…", self.rename), button("Delete…", self.delete)): top.addWidget(widget)
        tools = QHBoxLayout(); column.addLayout(tools)
        self.connect_button = button("Connect two…", self.add_cable, "Draw a cable between two devices")
        for widget in (button("Add device…", self.add_device, "Plan a device you have or want to buy", True), self.connect_button,
                       button("Add this computer", self.add_computer, "Use this computer's address to start the plan"), button("Tidy up", self.arrange, "Arrange the diagram in rows")): tools.addWidget(widget)
        tools.addStretch()
        for widget in (button("Network binder…", self.binder, "A printable document with port maps, labels, this diagram and the change history"), button("Save picture…", self.save_picture), button("Save list…", self.save_list, "A spreadsheet of every device")): tools.addWidget(widget)
        split = QSplitter(); column.addWidget(split, 1)
        self.scene = QGraphicsScene(self); self.canvas = Canvas(self.scene); self.scene.selectionChanged.connect(self.selected)
        self.list = EmptyTree(COLUMNS, "No devices yet. Connect to one, or choose Add device."); self.list.currentItemChanged.connect(self.listed)
        for index, width in enumerate((150, 140, 140, 140, 80, 250)): self.list.setColumnWidth(index, width)
        self.views = QTabWidget(); self.views.addTab(self.canvas, "Diagram"); self.views.addTab(self.list, "List"); split.addWidget(self.views)
        side = QTabWidget(); side.setMinimumWidth(330); split.addWidget(side); split.setSizes([860, 370]); split.setStretchFactor(0, 1); self.side = side
        self.inspector = QStackedWidget(); side.addTab(self.inspector, "Selected")
        self.inspector.addWidget(words("Select a device or a cable to see and change its details. Drag devices to move them. Hold Ctrl and turn the wheel to zoom.", "muted"))
        self.inspector.widget(0).setAlignment(Qt.AlignmentFlag.AlignTop); self.inspector.widget(0).setContentsMargins(4, 12, 4, 4)
        page = QWidget(); box = QVBoxLayout(page); box.setContentsMargins(4, 10, 4, 4); form = QFormLayout(); box.addLayout(form); box.addStretch(); self.fields = {}
        kind = QComboBox()
        for ident, title in KINDS.items(): kind.addItem(title, ident)
        kind.activated.connect(lambda _: self.edit("kind", kind.currentData()))
        for key, title, box in (("name", "Name", QLineEdit()), ("kind", "Type", kind), ("model", "Model", QLineEdit()), ("address", "Address", QLineEdit())):
            self.fields[key] = box; form.addRow(title, box)
            if isinstance(box, QLineEdit): box.editingFinished.connect(lambda k=key, b=box: self.edit(k, b.text().strip()))
        self.notes = QPlainTextEdit(); self.notes.setStyleSheet("font-family:'Segoe UI'; font-size:13px;"); self.notes.setMaximumHeight(90); self.notes.setPlaceholderText("Location, owner, anything worth remembering"); self.notes.textChanged.connect(lambda: self.edit("notes", self.notes.toPlainText())); form.addRow("Notes", self.notes)
        self.about = words("", "muted"); form.addRow("", self.about); form.addRow("", button("Remove device", self.remove)); self.inspector.addWidget(page)
        page = QWidget(); box = QVBoxLayout(page); box.setContentsMargins(4, 10, 4, 4); form = QFormLayout(); box.addLayout(form); box.addStretch(); self.cable = words(""); form.addRow(self.cable); self.ends = []
        for index in range(2):
            box = QLineEdit(); label = words(""); box.editingFinished.connect(lambda i=index, b=box: self.edit_end(i, b.text().strip())); form.addRow(label, box); self.ends.append((label, box))
        form.addRow("", button("Remove cable", self.remove)); self.inspector.addWidget(page)
        page = QWidget(); box = QVBoxLayout(page); box.addWidget(words("One row for each separate network. Keep guests, cameras and work apart by giving each its own VLAN and range.", "muted"))
        self.plan = QTableWidget(0, 3); self.plan.setHorizontalHeaderLabels(["VLAN", "Name", "Network"]); self.plan.verticalHeader().hide(); self.plan.horizontalHeader().setStretchLastSection(True); self.plan.setColumnWidth(0, 60); self.plan.setColumnWidth(1, 110)
        self.plan.cellChanged.connect(self.plan_edited); box.addWidget(self.plan, 1); line = QHBoxLayout(); box.addLayout(line)
        for widget in (button("Add network…", self.add_subnet), button("Remove", self.remove_subnet)): line.addWidget(widget)
        line.addStretch(); self.stage = button("Stage these VLANs on the connected switch", self.want_vlans, "Creates the missing VLANs. You review the commands before anything is sent."); box.addWidget(self.stage); side.addTab(page, "Address plan")
        self.checks = QPlainTextEdit(); self.checks.setObjectName("plain"); self.checks.setReadOnly(True); side.addTab(self.checks, "Checks")
        self.can_stage(False); self.rebuild()

    @property
    def network(self): return self.plans[self.name]

    def showEvent(self, event): super().showEvent(event); QTimer.singleShot(0, self.canvas.fit)

    def save(self):
        self.store.set_setting("network_plans", {name: plan.to_dict() for name, plan in self.plans.items()}); self.store.set_setting("network_plan", self.name)

    def changed(self, fit=False):
        self.save(); self.rebuild()
        if fit: self.canvas.fit()

    def rebuild(self):
        """Draw the current plan again, keeping what was selected."""
        kept, self.filling = self.chosen(), True
        self.picker.clear(); self.picker.addItems(list(self.plans)); self.picker.setCurrentText(self.name)
        self.scene.clear(); self.items = {}
        for node in self.network.nodes: self.items[node.id] = NodeItem(node, self); self.scene.addItem(self.items[node.id])
        pairs = {}
        for link in self.network.links:
            if link.a in self.items and link.b in self.items: pairs.setdefault(frozenset((link.a, link.b)), []).append(link)
        for links in pairs.values():
            for index, link in enumerate(links):
                offset = (index - (len(links) - 1) / 2) * 16 * (1 if link.a < link.b else -1)
                self.items[link.id] = WireItem(link, self.items[link.a], self.items[link.b], offset); self.scene.addItem(self.items[link.id])
        self.list.clear()
        by_name = sorted(self.network.nodes, key=lambda n: rows_order(n))
        for node, row in zip(by_name, rows(self.network)):
            item = QTreeWidgetItem(row); item.setData(0, Qt.ItemDataRole.UserRole, node.id); self.list.addTopLevelItem(item)
        self.plan.setRowCount(len(self.network.subnets))
        for index, subnet in enumerate(self.network.subnets):
            for place_, value in enumerate((subnet.vlan, subnet.name, subnet.network)): self.plan.setItem(index, place_, QTableWidgetItem(str(value)))
        found = problems(self.network); self.side.setTabText(2, f"Checks ({len(found)})" if found else "Checks")
        self.checks.setPlainText("\n\n".join(found) if found else "Nothing stands out. The checks look for shared addresses, overlapping networks, ports used twice, loops and devices that are not connected.")
        self.connect_button.setEnabled(len(self.network.nodes) > 1)
        self.filling = False
        for ident in kept:
            if ident in self.items: self.items[ident].setSelected(True)
        self.selected()

    def chosen(self): return [ident for ident, item in self.items.items() if item.isSelected()]

    def selected(self):
        if self.filling: return
        chosen = self.chosen(); node = self.network.node(chosen[0]) if len(chosen) == 1 else None
        link = next((l for l in self.network.links if [l.id] == chosen), None)
        self.filling = True
        if node:
            for key, box in self.fields.items():
                if isinstance(box, QComboBox): box.setCurrentIndex(box.findData(node.kind))
                else: box.setText(getattr(node, key))
            self.notes.setPlainText(node.notes)
            self.about.setText(("Found by the app. What you type here is kept when the device is read again." if node.found else "Planned. It turns solid when the app finds a device with this name.") + (f"\nPhones plugged into it: {node.phones}" if node.phones else ""))
        if link:
            self.cable.setText("Found by the app." if link.found else "Planned cable.")
            for (label, box), ident, port in zip(self.ends, (link.a, link.b), (link.a_port, link.b_port)): label.setText("Port on " + self.network.node(ident).name); box.setText(port)
        self.inspector.setCurrentIndex(1 if node else 2 if link else 0); self.filling = False

    def listed(self, item, _=None):
        if self.filling or not item: return
        self.scene.clearSelection(); self.items[item.data(0, Qt.ItemDataRole.UserRole)].setSelected(True)

    def edit(self, key, value):
        chosen = self.chosen(); node = self.network.node(chosen[0]) if len(chosen) == 1 else None
        if self.filling or not node or getattr(node, key) == value: return
        if key == "name" and not value: self.selected(); return
        setattr(node, key, value)
        if key not in node.edited: node.edited.append(key)
        self.save()
        if key != "notes": QTimer.singleShot(0, self.rebuild)  # after the field that changed has finished

    def edit_end(self, index, value):
        link = next((l for l in self.network.links if [l.id] == self.chosen()), None)
        if self.filling or not link or (link.a_port, link.b_port)[index] == value: return
        setattr(link, ("a_port", "b_port")[index], value); self.save(); QTimer.singleShot(0, self.rebuild)

    def open(self, name): self.name = name; self.scene.clearSelection(); self.changed(True)

    def ask_name(self, title, text=""):
        name, ok = QInputDialog.getText(self, title, "Name of this network:", text=text); name = name.strip()
        if not ok or not name or name == text: return ""
        if name in self.plans: QMessageBox.warning(self, title, "There is already a network with that name."); return ""
        return name

    def new(self):
        if name := self.ask_name("New network"): self.plans[name] = Network(); self.open(name)

    def rename(self):
        if name := self.ask_name("Rename network", self.name):
            self.plans = {name if key == self.name else key: plan for key, plan in self.plans.items()}; self.name = name; self.changed()

    def delete(self):
        if QMessageBox.question(self, "Delete network", f"Delete the plan \"{self.name}\" with its {len(self.network.nodes)} devices? This cannot be undone. The devices themselves are not affected.") != QMessageBox.StandardButton.Yes: return
        del self.plans[self.name]; self.plans = self.plans or {"My network": Network()}; self.open(next(iter(self.plans)))

    def add_device(self):
        dialog = DeviceDialog(self.network, self); chosen = self.chosen()
        if len(chosen) == 1: dialog.to.setCurrentIndex(max(0, dialog.to.findData(chosen[0])))
        if dialog.exec() != QDialog.DialogCode.Accepted: return
        near = self.network.node(dialog.to.currentData())
        node = Node(dialog.name.text().strip(), dialog.kind.currentData(), dialog.model.text().strip(), dialog.address.text().strip()); node.x, node.y = place(self.network, near)
        node.edited = [key for key in ("kind", "model", "address") if key == "kind" or getattr(node, key)]
        self.network.nodes.append(node)
        if near: self.network.links.append(Link(near.id, node.id))
        self.changed(True)

    def add_cable(self):
        dialog = CableDialog(self.network, [ident for ident in self.chosen() if self.network.node(ident)], self)
        if dialog.exec() != QDialog.DialogCode.Accepted: return
        self.network.links.append(Link(dialog.ends[0].currentData(), dialog.ends[1].currentData(), dialog.ports[0].text().strip(), dialog.ports[1].text().strip())); self.changed()

    def add_computer(self):
        import ipaddress
        found = local_networks()
        if not found: QMessageBox.information(self, "Add this computer", "This computer has no network address right now. Connect it to your network first."); return
        choice = found[0]
        if len(found) > 1:
            names = [f"{name}: {address}" for name, address in found]
            text, ok = QInputDialog.getItem(self, "Add this computer", "Which connection leads to your network?", names, 0, False)
            if not ok: return
            choice = found[names.index(text)]
        node = next((n for n in self.network.nodes if n.name == "This computer"), None)
        if node is None: node = Node("This computer", "computer", found=True); node.x, node.y = place(self.network); self.network.nodes.append(node)
        node.address = choice[1]; space = str(ipaddress.IPv4Interface(choice[1]).network)
        if not any(s.network == space for s in self.network.subnets): self.network.subnets.insert(0, Subnet(1, "Existing network", space))
        self.changed(True)

    def remove(self):
        chosen = self.chosen()
        named = [self.network.node(ident).name for ident in chosen if self.network.node(ident)]
        if named and QMessageBox.question(self, "Remove device", f"Remove {', '.join(named)} and its cables from this plan? The device itself is not affected.") != QMessageBox.StandardButton.Yes: return
        for ident in chosen: self.network.remove(ident)
        self.changed()

    def arrange(self): tidy(self.network); self.changed(True)

    def see(self, device):
        """A device was read. Add it and its neighbors when the user wants that."""
        if not self.auto.isChecked(): return
        first = not self.network.nodes; merge(self.network, device)
        if first: tidy(self.network)
        self.changed(self.isVisible())

    def add_subnet(self):
        used = {s.vlan for s in self.network.subnets}; vlan, ok = QInputDialog.getInt(self, "Add network", "VLAN number, from 1 to 4094:", next(n for n in range(10, 4094, 10) if n not in used), 1, 4094)
        if not ok: return
        name, ok = QInputDialog.getText(self, "Add network", "What is it for? Such as Guests or Cameras:")
        if ok: self.network.subnets.append(Subnet(vlan, name.strip(), suggest_network(self.network, vlan))); self.changed()

    def remove_subnet(self):
        row = self.plan.currentRow()
        if 0 <= row < len(self.network.subnets): del self.network.subnets[row]; self.changed()

    def plan_edited(self, row, column):
        if self.filling: return
        subnet, text = self.network.subnets[row], self.plan.item(row, column).text().strip()
        if column == 0 and text.isdigit() and 1 <= int(text) <= 4094: subnet.vlan = int(text)
        elif column == 1: subnet.name = text
        elif column == 2: subnet.network = text
        self.save(); QTimer.singleShot(0, self.rebuild)

    def can_stage(self, possible): self.stage.setEnabled(possible)

    def want_vlans(self):
        wanted = {s.vlan: re.sub(r"[^A-Za-z0-9_-]+", "_", s.name).strip("_")[:32] or f"VLAN{s.vlan:04d}" for s in self.network.subnets if s.vlan != 1}
        self.vlans_wanted.emit(wanted)

    def picture(self):
        area = self.scene.itemsBoundingRect().adjusted(-30, -30, 30, 30); scale = min(2.0, 12000 / max(area.width(), area.height()))
        image = QImage(int(area.width() * scale), int(area.height() * scale), QImage.Format.Format_ARGB32); image.fill(QColor(FIELD))
        kept = self.chosen(); self.scene.clearSelection(); p = QPainter(image); p.setRenderHint(QPainter.RenderHint.Antialiasing); self.scene.render(p, QRectF(image.rect()), area); p.end()
        for ident in kept: self.items[ident].setSelected(True)
        return image

    def picture_of(self, name):
        """The diagram of any plan. Another one is drawn for a moment and then put back."""
        shown = self.name
        if name == shown: return self.picture()
        try: self.name = name; self.rebuild(); return self.picture()
        finally: self.name = shown; self.rebuild()

    def binder(self):
        from .binder_ui import BinderDialog, show
        dialog = BinderDialog(self.store, self, self)
        if dialog.exec() == QDialog.DialogCode.Accepted: show(dialog.path)

    def save_picture(self):
        if not self.network.nodes: QMessageBox.information(self, "Save picture", "Add a device first."); return
        name, _ = QFileDialog.getSaveFileName(self, "Save picture", str(Path.home() / "network-plan.png"), "Pictures (*.png)")
        if name and not self.picture().save(name): QMessageBox.warning(self, "Picture not saved", "The file could not be written. Choose another folder.")

    def save_list(self):
        name, _ = QFileDialog.getSaveFileName(self, "Save list", str(Path.home() / "network-plan.csv"), "Spreadsheets (*.csv)")
        if not name: return
        try: self.write_list(name)
        except OSError as error: QMessageBox.warning(self, "List not saved", str(error))

    def write_list(self, name):
        # Names come from devices. A leading = or + would be run as a formula by a spreadsheet.
        safe = lambda text: "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
        with open(name, "w", newline="", encoding="utf-8-sig") as file: csv.writer(file).writerows([COLUMNS] + [[safe(cell) for cell in row] for row in rows(self.network)])


def rows_order(node):
    from .topology import RANK
    return RANK.get(node.kind, 3), node.name.lower()

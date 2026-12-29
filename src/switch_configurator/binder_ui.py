"""Choose what goes into the site binder, write it, and keep it up to date."""
import os
from pathlib import Path
import re
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLocale, QMarginsF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextDocument
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout
from .binder import SECTIONS, build
from .dialogs import words
from .theme import fit
from .topology import host
from .wording import when

DEFAULT = ("diagram", "ports", "labels", "history")


def printable(image):
    """The dark diagram as dark lines on white paper."""
    image = image.convertToFormat(QImage.Format.Format_Grayscale8); image.invertPixels(); image = image.convertToFormat(QImage.Format.Format_RGB32)
    ground = image.pixelColor(0, 0).lightnessF(); painter = QPainter(image)  # lift the background to white
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_ColorDodge); painter.fillRect(image.rect(), QColor.fromRgbF(*[max(0.0, 1 - ground)] * 3)); painter.end()
    if image.width() > 2400: image = image.scaledToWidth(2400, Qt.TransformationMode.SmoothTransformation)
    data = QByteArray(); buffer = QBuffer(data); buffer.open(QIODevice.OpenModeFlag.WriteOnly); image.save(buffer, "PNG")
    width = min(620, int(image.width() * 0.6), int(700 * image.width() / max(1, image.height())))
    return f"<img width='{width}' src='data:image/png;base64,{bytes(data.toBase64()).decode()}'>"


def write(html, path):
    """Write beside the old file first, so that a failure never leaves half a binder."""
    path = Path(path); part = path.with_name(path.name + ".part")
    try:
        if path.suffix.lower() in (".html", ".htm"): part.write_text(html, encoding="utf-8")
        else:
            writer = QPdfWriter(str(part)); writer.setTitle(path.stem); writer.setCreator("Network Provisioning Studio")
            letter = QLocale.system().measurementSystem() == QLocale.MeasurementSystem.ImperialUSSystem
            writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.Letter if letter else QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait, QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter))
            # Qt adds its own margins of 2 cm and the page numbers.
            writer.setResolution(300)
            document = QTextDocument(); document.setHtml(html); document.print_(writer); del writer
        if not part.exists() or not part.stat().st_size: raise OSError("The file could not be written. Choose another folder.")
        os.replace(part, path)
    except PermissionError: raise OSError(f"{path.name} could not be replaced. Close it if it is open in another program.") from None
    finally: part.unlink(missing_ok=True)


def chosen(store, topology, plan, without):
    """Devices in this plan that were read, except the ones left out."""
    known = {host(n.name) for n in topology.plans[plan].nodes}
    return [r for r in store.records() if host(r["name"]) in known and [r["name"], r["model"]] not in without]


def make(store, topology, options):
    plan, sections = options["plan"], options["sections"]
    picture = printable(topology.picture_of(plan)) if "diagram" in sections and topology.plans[plan].nodes else ""
    write(build(options["title"], topology.plans[plan], chosen(store, topology, plan, options["without"]), store.history(2000), sections, picture), options["path"])


def keep_current(store, topology):
    """Write the binder again after a device was read or changed. Returns a problem in words, or an empty text."""
    options = store.setting("binder", {})
    if not options.get("auto"): return ""
    if options["plan"] not in topology.plans:
        store.set_setting("binder", options | {"auto": False}); return f"The binder is no longer kept up to date, because the network plan \"{options['plan']}\" was renamed or deleted. Save it again from the Plan page."
    try: make(store, topology, options)
    except OSError as error: return "The binder was not updated. " + str(error)
    return ""


class BinderDialog(QDialog):
    def __init__(self, store, topology, parent=None):
        super().__init__(parent)
        self.store, self.topology, self.path = store, topology, ""
        self.old = store.setting("binder", {}); same = self.old.get("plan") == topology.name
        without = self.old.get("without", []) if same else []
        self.setWindowTitle("Network binder"); fit(self, 600, 640)
        column = QVBoxLayout(self); column.addWidget(words("Network binder", "brand"))
        column.addWidget(words("One document to print or hand over: what you have, what is plugged in where, and what was changed. It uses what was last read from each device, and never contains passwords or configurations."))
        self.title = QLineEdit(self.old.get("title", "") if same else topology.name); self.title.setAccessibleName("Title"); column.addWidget(words("Title", "muted")); column.addWidget(self.title)
        column.addWidget(words("Devices", "muted"))
        self.devices = QListWidget(); column.addWidget(self.devices, 1)
        for r in chosen(store, topology, topology.name, []):
            item = QListWidgetItem(f"{r['name']}  {r['model']}  (read {when(r['date'])})"); item.setData(Qt.ItemDataRole.UserRole, [r["name"], r["model"]])
            item.setCheckState(Qt.CheckState.Unchecked if [r["name"], r["model"]] in without else Qt.CheckState.Checked); self.devices.addItem(item)
        if not self.devices.count(): column.addWidget(words("No device in this plan was read since this feature was added. Connect to one, with Add devices I connect to switched on, to include its ports.", "warning"))
        self.boxes = {}
        for key, text in SECTIONS.items():
            box = QCheckBox(text + (". It lists weak spots, so keep that copy private" if key == "health" else "")); box.setChecked(key in self.old.get("sections", DEFAULT)); self.boxes[key] = box; column.addWidget(box)
        self.auto = QCheckBox("Keep this file up to date whenever a device is read or changed"); self.auto.setChecked(bool(same and self.old.get("auto"))); column.addSpacing(8); column.addWidget(self.auto)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel); save = buttons.addButton("Save binder…", QDialogButtonBox.ButtonRole.AcceptRole); save.setObjectName("primary")
        save.clicked.connect(self.save); buttons.rejected.connect(self.reject); column.addWidget(buttons)

    def options(self, path):
        items = [self.devices.item(i) for i in range(self.devices.count())]
        return {"title": self.title.text().strip() or self.topology.name, "plan": self.topology.name, "path": str(path), "auto": self.auto.isChecked(),
                "sections": [key for key, box in self.boxes.items() if box.isChecked()], "without": [i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() != Qt.CheckState.Checked]}

    def save(self):
        start = self.old.get("path") if self.old.get("plan") == self.topology.name else ""
        name = re.sub(r'[<>:"/\\|?*]+', " ", self.title.text()).strip() or "Network"
        path, _ = QFileDialog.getSaveFileName(self, "Save binder", start or str(Path.home() / "Documents" / f"{name} binder.pdf"), "PDF, to print (*.pdf);;Web page (*.html)")
        if path: self.store_to(path)

    def store_to(self, path):
        options = self.options(path)
        try: make(self.store, self.topology, options)
        except OSError as error: QMessageBox.warning(self, "Binder not saved", str(error)); return
        self.store.set_setting("binder", options); self.path = str(path); self.accept()


def show(path): QDesktopServices.openUrl(QUrl.fromLocalFile(path))

"""Front-panel view: a list widget with its own geometry, so selection, keyboard and tooltips stay standard."""
from PySide6.QtCore import QItemSelection, QItemSelectionModel, QModelIndex, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QRegion
from .theme import CABLE, CABLE_INK, ERROR, LINK, MUTED, PLATE, SOCKET, TEXT, face, text_font
from PySide6.QtWidgets import (QAbstractItemView, QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem)

NAME = Qt.ItemDataRole.UserRole
JACK = NAME + 1  # dict: label, vlan, status, uplink, bottom, pending, neighbor, color
FACE = NAME + 2  # dict: title, lines, led, and for a port: plug (cable color) and mark

MARGIN, GAP, HEAD, EAR = 6, 18, 24, 30
CARD = QSize(196, 96)
BLOCKED = {"err-disabled": "!", "disabled": "×"}


def draw_socket(painter, body, mark, color=None, pending=False, notch=0):
    """A port opening. A linked port holds a plug in its VLAN's cable color; the number is always written too."""
    painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor(SOCKET)); painter.drawRoundedRect(body, 2, 2)
    if notch: painter.drawRect(QRectF(body.center().x() - body.width() * .2, body.top() - 3 if notch < 0 else body.bottom(), body.width() * .4, 3))
    if color:
        painter.setBrush(QColor(color)); painter.drawRoundedRect(body.adjusted(3, 3, -3, -3), 2, 2)
    if pending:
        painter.setBrush(Qt.BrushStyle.NoBrush); painter.setPen(QPen(QColor("#ffffff"), 2)); painter.drawRoundedRect(body.adjusted(-1, -1, 1, 1), 3, 3)
    painter.setPen(QColor("#17150a" if color else MUTED)); painter.setFont(face(9, bool(color)))
    painter.drawText(body, Qt.AlignmentFlag.AlignCenter, mark)


class JackDelegate(QStyledItemDelegate):
    """One socket. State is shown by shape and text as well as color: plugged, empty, crossed or marked '!'."""
    def paint(self, painter, option, index):
        jack = index.data(JACK)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not option.state & QStyle.StateFlag.State_Enabled: painter.setOpacity(.2)
        rect = QRectF(option.rect).adjusted(1, 1, -1, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            painter.setBrush(QColor(CABLE)); painter.setPen(Qt.PenStyle.NoPen); painter.drawRoundedRect(rect, 4, 4)
        elif option.state & QStyle.StateFlag.State_HasFocus:
            painter.setPen(QPen(QColor(CABLE), 1, Qt.PenStyle.DotLine)); painter.drawRoundedRect(rect, 4, 4)
        status, bottom = jack["status"], jack["bottom"]
        width, height = min(rect.width() - 4, 52), rect.height() - 29 - (8 if jack["uplink"] else 0)
        left = rect.center().x() - width / 2
        number = QRectF(rect.left(), rect.bottom() - 17 if bottom else rect.top() + 1, rect.width(), 16)
        body = QRectF(left, rect.top() + 4 if bottom else rect.bottom() - 4 - height, width, height)
        led = QRectF(rect.center().x() - 6, number.top() - 5 if bottom else number.bottom() + 2, 12, 3)
        if jack["uplink"]: body.moveTop(led.top() - 5 - height if bottom else led.bottom() + 5)
        painter.setPen(QColor(CABLE_INK if selected else TEXT)); painter.setFont(face(9))
        painter.drawText(number, Qt.AlignmentFlag.AlignCenter, jack["label"] + ("*" if jack["pending"] else ""))
        painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor({"connected": LINK, "err-disabled": ERROR}.get(status, "#23292c"))); painter.drawRect(led)
        color = {"connected": jack["color"], "err-disabled": ERROR}.get(status)
        draw_socket(painter, body, BLOCKED.get(status, jack["vlan"]), color, jack["pending"], 0 if jack["uplink"] else 1 if bottom else -1)
        if jack["neighbor"]:
            painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor(CABLE_INK if selected else CABLE))
            painter.drawEllipse(QRectF(led.right() + 4, led.center().y() - 2.5, 5, 5))
        painter.restore()


class CardDelegate(QStyledItemDelegate):
    """One card for a port, an interface, an outlet or an access point."""
    def paint(self, painter, option, index):
        card = index.data(FACE)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.setPen(QPen(QColor(CABLE), 1.5) if option.state & QStyle.StateFlag.State_HasFocus and not selected else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(CABLE if selected else "#343b40")); painter.drawRoundedRect(rect, 5, 5)
        left = rect.left() + 12
        if "mark" in card:
            draw_socket(painter, QRectF(left, rect.top() + 14, 42, 34), card["mark"], card["plug"], card.get("pending", False), -1)
            left += 52
        room = rect.right() - 10 - left
        def line(text, top, font, color, start=left, width=room):
            painter.setFont(font); painter.setPen(QColor(color))
            painter.drawText(QRectF(start, top, width, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(width)))
        line(card["title"], rect.top() + 9, face(10, True), CABLE_INK if selected else TEXT)
        soft = "#1d4357" if selected else "#c3cbcf"
        for n, text in enumerate(card["lines"]):
            shift = 0
            if n == 0 and card["led"]:
                painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor(CABLE_INK if selected else card["led"])); painter.drawRect(QRectF(left, rect.top() + 39, 9, 4)); shift = 15
            # Lines below the socket use the whole width.
            whole = n == 1 and "mark" in card
            line(text, rect.top() + 31 + 24 * n, text_font(9), soft, rect.left() + 12 if whole else left + shift, rect.width() - 22 if whole else room - shift)
        painter.restore()


class PortPanel(QListWidget):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.rects, self.plates, self.headings = [], [], []
        self.members, self.sections = None, []
        self.extent, self.anchor, self.origin, self.band = QSize(), None, None, None
        self.cards, self.jacks = CardDelegate(self), JackDelegate(self)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setAccessibleName("Switch ports")

    def clear(self):
        self.sections = []  # the old headings must not be laid out over a half-filled list
        super().clear()

    def show_panel(self, members):
        if self.members is None: self.anchor = None
        self.members, self.sections = members, []
        self.setItemDelegate(self.jacks); self.doItemsLayout()

    def show_cards(self, sections):
        """sections: [(heading, number of consecutive items)]"""
        self.members, self.sections, self.anchor = None, sections, None
        self.setItemDelegate(self.cards); self.doItemsLayout()

    def arrange(self):
        width = max(self.viewport().width(), 200)
        self.rects, self.plates, self.headings = [QRect() for _ in range(self.count())], [], []
        self.extent = QSize()
        if self.members is not None: self.arrange_panel(width)
        else: self.arrange_cards(width)
        # The switch takes the height it needs; the rest of the page goes to the port's details.
        self.setMaximumHeight(max(self.extent.height(), 120) if self.members is not None else 16777215)

    def arrange_panel(self, width):
        rows = {self.item(i).data(NAME): i for i in range(self.count())}
        def needed(tile): return max((sum(max(g.columns * tile, 74) + GAP for g in m.groups) - GAP for m in self.members), default=0) + 2 * (MARGIN + EAR)
        tile = next((size for size in range(88, 26, -1) if needed(size) <= width), 26)
        tall = 58 if tile < 48 else 78
        top = right = MARGIN
        for member in self.members:
            left, inner = MARGIN + EAR, top + (HEAD if member.title else 4)
            if member.title: self.headings.append((QRect(left, top, 400, HEAD), member.title, True))
            for group in member.groups:
                wide = max(group.columns * tile, 74)
                self.headings.append((QRect(left, inner, wide + GAP - 2, HEAD), group.title, False))
                for cell in group.cells:
                    if cell.name in rows: self.rects[rows[cell.name]] = QRect(left + cell.column * tile, inner + HEAD + cell.row * tall, tile, tall)
                left += wide + GAP
            bottom = inner + HEAD + 2 * tall + 12
            self.plates.append(QRect(MARGIN, top - 4, left - GAP + EAR - MARGIN, bottom - top + 4))
            right, top = max(right, left - GAP + EAR + MARGIN), bottom + 14
        self.extent = QSize(right, top - 14 + MARGIN)

    def arrange_cards(self, width):
        across, top, item = max(1, (width - 2 * MARGIN) // CARD.width()), MARGIN, 0
        for heading, count in self.sections:
            self.headings.append((QRect(MARGIN, top, width - 2 * MARGIN, HEAD), heading, True)); top += HEAD + 4
            for n in range(count):
                self.rects[item + n] = QRect(MARGIN + n % across * CARD.width(), top + n // across * CARD.height(), CARD.width() - 4, CARD.height() - 4)
            item += count; top += -(-count // across) * CARD.height() + 12
        self.extent = QSize(MARGIN * 2 + CARD.width(), top)

    def reveal_match(self):
        """Bring the first port that passed the filter into view."""
        for row in range(self.count()):
            if self.item(row).flags() & Qt.ItemFlag.ItemIsEnabled: self.scrollTo(self.model().index(row, 0)); return

    # Geometry required by QAbstractItemView
    def doItemsLayout(self):
        self.arrange()
        QAbstractItemView.doItemsLayout(self)

    def resizeEvent(self, event):
        QAbstractItemView.resizeEvent(self, event)
        self.doItemsLayout()

    def updateGeometries(self):
        view = self.viewport().size()
        for bar, total, page in ((self.horizontalScrollBar(), self.extent.width(), view.width()), (self.verticalScrollBar(), self.extent.height(), view.height())):
            bar.setPageStep(page); bar.setSingleStep(24); bar.setRange(0, max(0, total - page))

    def horizontalOffset(self): return self.horizontalScrollBar().value()
    def verticalOffset(self): return self.verticalScrollBar().value()
    def offset(self): return QPoint(self.horizontalOffset(), self.verticalOffset())
    def scrollContentsBy(self, dx, dy): self.viewport().update()
    def isIndexHidden(self, index): return False

    def visualRect(self, index):
        if not index.isValid() or index.row() >= len(self.rects): return QRect()
        return self.rects[index.row()].translated(-self.offset())

    def indexAt(self, point):
        spot = point + self.offset()
        return next((self.model().index(row, 0) for row, rect in enumerate(self.rects) if rect.contains(spot)), QModelIndex())

    def scrollTo(self, index, hint=QAbstractItemView.ScrollHint.EnsureVisible):
        rect, view = self.visualRect(index), self.viewport().rect()
        if rect.isEmpty(): return
        for bar, low, high, end in ((self.horizontalScrollBar(), rect.left(), rect.right(), view.width()), (self.verticalScrollBar(), rect.top(), rect.bottom(), view.height())):
            if low < 0: bar.setValue(bar.value() + low - MARGIN)
            elif high > end: bar.setValue(bar.value() + high - end + MARGIN)

    def visualRegionForSelection(self, selection): return QRegion(self.viewport().rect())

    def moveCursor(self, action, modifiers):
        Move = QAbstractItemView.CursorAction
        usable = [row for row in range(self.count()) if self.model().index(row, 0).flags() & Qt.ItemFlag.ItemIsEnabled]
        if not usable: return QModelIndex()
        row = self.currentIndex().row()
        if row not in usable: return self.model().index(usable[0], 0)
        if action in (Move.MoveHome, Move.MoveEnd): return self.model().index(usable[0 if action == Move.MoveHome else -1], 0)
        if action in (Move.MoveNext, Move.MovePrevious):
            return self.model().index(usable[max(0, min(len(usable) - 1, usable.index(row) + (1 if action == Move.MoveNext else -1)))], 0)
        dx, dy = {Move.MoveLeft: (-1, 0), Move.MoveRight: (1, 0)}.get(action, (0, -1 if action in (Move.MoveUp, Move.MovePageUp) else 1))
        here, best = self.rects[row].center(), None
        for other in usable:
            step = self.rects[other].center() - here
            along, across = step.x() * dx + step.y() * dy, abs(step.x() * dy) + abs(step.y() * dx)
            if along > 0 and (best is None or along + 3 * across < best[0]): best = (along + 3 * across, other)
        return self.model().index(best[1] if best else row, 0)

    def setSelection(self, rect, command):
        area, selection = rect.normalized().translated(self.offset()), QItemSelection()
        for row, spot in enumerate(self.rects):
            if spot.intersects(area): index = self.model().index(row, 0); selection.select(index, index)
        self.selectionModel().select(selection, command)

    # Mouse: Shift takes the numeric range; dragging draws a box
    def mousePressEvent(self, event):
        index, left = self.indexAt(event.position().toPoint()), event.button() == Qt.MouseButton.LeftButton
        if left and index.isValid() and event.modifiers() & Qt.KeyboardModifier.ShiftModifier and self.anchor is not None and self.anchor < self.count():
            first, last = sorted((self.anchor, index.row()))
            selection = QItemSelection(self.model().index(first, 0), self.model().index(last, 0))
            self.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            return
        if left:
            self.anchor = index.row() if index.isValid() else None
            self.origin = event.position().toPoint() + self.offset()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.origin is not None and self.state() == QAbstractItemView.State.DragSelectingState:
            self.band = QRect(self.origin, event.position().toPoint() + self.offset()).normalized(); self.viewport().update()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.origin = self.band = None; self.viewport().update()

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(-self.offset())
        painter.setPen(Qt.PenStyle.NoPen)
        for plate in self.plates:
            painter.setBrush(QColor(PLATE)); painter.drawRoundedRect(plate, 5, 5)
            painter.setBrush(QColor(SOCKET))  # rack screw holes
            for x in (plate.left() + 9, plate.right() - 18):
                for y in (plate.top() + 16, plate.bottom() - 24): painter.drawRoundedRect(QRectF(x, y, 9, 8), 4, 4)
        for rect, text, strong in self.headings:
            painter.setPen(QColor(TEXT if strong else "#c3cbcf")); painter.setFont(face(11 if strong else 9, strong))
            painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        painter.translate(self.offset())
        for row in range(min(self.count(), len(self.rects))):
            index = self.model().index(row, 0)
            option = QStyleOptionViewItem(); self.initViewItemOption(option)
            option.rect = self.visualRect(index)
            if not option.rect.intersects(event.rect()): continue
            option.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus | QStyle.StateFlag.State_Enabled)
            if index.flags() & Qt.ItemFlag.ItemIsEnabled: option.state |= QStyle.StateFlag.State_Enabled
            if self.selectionModel().isSelected(index): option.state |= QStyle.StateFlag.State_Selected
            if self.hasFocus() and index == self.currentIndex(): option.state |= QStyle.StateFlag.State_HasFocus
            self.itemDelegate().paint(painter, option, index)
        if self.band:
            painter.setBrush(QColor(143, 208, 242, 50)); painter.setPen(QPen(QColor(CABLE), 1))
            painter.drawRect(self.band.translated(-self.offset()))

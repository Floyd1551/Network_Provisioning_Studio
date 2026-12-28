"""Front-panel view: a list widget with its own geometry, so selection, keyboard and tooltips stay standard."""
from PySide6.QtCore import QItemSelection, QItemSelectionModel, QModelIndex, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRegion
from PySide6.QtWidgets import (QAbstractItemView, QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem)

NAME = Qt.ItemDataRole.UserRole
JACK = NAME + 1  # dict: label, vlan, status, uplink, bottom, pending, neighbor

MARGIN, GAP, HEAD, TILE_H = 14, 18, 22, 58
CARD = QSize(156, 98)
COLORS = {"connected": "#63dfbd", "err-disabled": "#ffbc75"}


def text_font(size, bold=False):
    font = QFont("Segoe UI", size); font.setBold(bold)
    return font


class JackDelegate(QStyledItemDelegate):
    """One socket. State is shown by shape as well as color: filled, hollow, crossed or marked '!'."""
    def paint(self, painter, option, index):
        jack = index.data(JACK)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not option.state & QStyle.StateFlag.State_Enabled: painter.setOpacity(.22)
        rect = QRectF(option.rect).adjusted(1.5, 1.5, -1.5, -1.5)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setBrush(QColor("#1d5049")); painter.setPen(QPen(QColor("#7ff0d8"), 2)); painter.drawRoundedRect(rect, 4, 4)
        elif option.state & QStyle.StateFlag.State_HasFocus:
            painter.setPen(QPen(QColor("#8d9dae"), 1, Qt.PenStyle.DotLine)); painter.drawRoundedRect(rect, 4, 4)
        number = QRectF(rect.left(), rect.bottom() - 17 if jack["bottom"] else rect.top() + 1, rect.width(), 16)
        painter.setPen(QColor("#c3d0de")); painter.setFont(text_font(8, True))
        painter.drawText(number, Qt.AlignmentFlag.AlignCenter, jack["label"])
        width = min(rect.width() - 4, 38)
        body = QRectF(rect.center().x() - width / 2, rect.top() + (3 if jack["bottom"] else 18), width, 32 if not jack["uplink"] else 24)
        if jack["uplink"] and jack["bottom"]: body.moveTop(rect.top() + 9)
        status = jack["status"]
        color = QColor(COLORS.get(status, "#6f8093"))
        painter.setBrush(QColor("#1f6b5d" if status == "connected" else "#5a3d1c" if status == "err-disabled" else "#0a1019"))
        painter.setPen(QPen(color, 1.5)); painter.drawRoundedRect(body, 2, 2)
        if status == "disabled":
            painter.setPen(QPen(QColor("#53616f"), 1.2))
            painter.drawLine(body.topLeft(), body.bottomRight()); painter.drawLine(body.topRight(), body.bottomLeft())
        painter.setPen(QColor("#ffffff" if status in COLORS else "#9fb0c3")); painter.setFont(text_font(8))
        painter.drawText(body, Qt.AlignmentFlag.AlignCenter, "!" if status == "err-disabled" else jack["vlan"])
        painter.setPen(Qt.PenStyle.NoPen)
        if jack["neighbor"]:
            painter.setBrush(QColor("#7cc4ff")); painter.drawEllipse(QRectF(body.right() - 7, body.top() + 2, 5, 5))
        if jack["pending"]:
            painter.setBrush(QColor("#ffd34d")); painter.drawPolygon([body.topLeft(), body.topLeft() + QPoint(10, 0), body.topLeft() + QPoint(0, 10)])
        painter.restore()


class PortPanel(QListWidget):
    def __init__(self, cards):
        super().__init__()
        self.rects, self.plates, self.headings = [], [], []
        self.members, self.sections = None, []
        self.extent, self.anchor, self.origin, self.band = QSize(), None, None, None
        self.cards, self.jacks = cards, JackDelegate(self)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setAccessibleName("Switch ports")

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

    def arrange_panel(self, width):
        rows = {self.item(i).data(NAME): i for i in range(self.count())}
        def needed(tile): return max((sum(max(g.columns * tile, 74) + GAP for g in m.groups) - GAP for m in self.members), default=0) + 4 * MARGIN
        tile = next((size for size in range(64, 30, -1) if needed(size) <= width), 30)
        top = right = MARGIN
        for member in self.members:
            left, inner = 2 * MARGIN, top + (HEAD if member.title else 6)
            if member.title: self.headings.append((QRect(left, top, 400, HEAD), member.title, True))
            for group in member.groups:
                wide = max(group.columns * tile, 74)
                self.headings.append((QRect(left, inner, wide + GAP - 2, HEAD), group.title, False))
                for cell in group.cells:
                    if cell.name in rows: self.rects[rows[cell.name]] = QRect(left + cell.column * tile, inner + HEAD + cell.row * TILE_H, tile, TILE_H)
                left += wide + GAP
            bottom = inner + HEAD + 2 * TILE_H + 10
            self.plates.append(QRect(MARGIN, top - 4, left - GAP, bottom - top + 4))
            right, top = max(right, left - GAP + 2 * MARGIN), bottom + GAP
        self.extent = QSize(right, top - GAP + MARGIN)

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
        painter.setBrush(QColor("#1b2635")); painter.setPen(QPen(QColor("#3a4b60"), 1.5))
        for plate in self.plates: painter.drawRoundedRect(plate, 7, 7)
        for rect, text, strong in self.headings:
            painter.setPen(QColor("#e7eef7" if strong else "#8d9dae")); painter.setFont(text_font(9 if strong else 8, strong))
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
            painter.setBrush(QColor(92, 228, 197, 40)); painter.setPen(QPen(QColor("#5ce4c5"), 1))
            painter.drawRect(self.band.translated(-self.offset()))

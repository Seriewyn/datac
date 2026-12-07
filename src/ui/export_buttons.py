"""Adjacent export buttons with a diagonal seam."""

from math import ceil

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QPainter, QPixmap, QPolygon, QRegion
from PySide6.QtWidgets import (
    QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QStyleOptionFocusRect, QWidget,
)


SLANT = 8
GAP = 2
OVERLAP = SLANT - GAP


class ExportButton(QPushButton):
    def __init__(self, left, parent):
        super().__init__(parent)
        self.left = left

    def sizeHint(self):
        return super().sizeHint() + QSize(SLANT, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Route clicks in the overlapping rectangles to the visible button.
        width, height = self.width(), self.height()
        if self.left:
            corners = [(0, 0), (width, 0), (width - SLANT, height), (0, height)]
        else:
            corners = [(SLANT, 0), (width, 0), (width, height), (0, height)]
        self.setMask(QRegion(QPolygon([QPoint(x, y) for x, y in corners])))

    def paintEvent(self, event):
        style = self.style()
        option = QStyleOptionButton()
        self.initStyleOption(option)
        width, height = self.width(), self.height()
        if width <= SLANT or height <= 1:
            super().paintEvent(event)
            return

        # Shear only the inner side of a native button so its border follows the seam.
        bezel = QStyleOptionButton(option)
        bezel.rect = QRect(0, 0, width - SLANT, height)
        ratio = self.devicePixelRatioF()
        surface = QPixmap(ceil(bezel.rect.width() * ratio), ceil(height * ratio))
        surface.setDevicePixelRatio(ratio)
        surface.fill(Qt.GlobalColor.transparent)
        with QPainter(surface) as painter:
            style.drawControl(QStyle.ControlElement.CE_PushButtonBevel, bezel, painter, self)

        split = width // 2
        left_half = QRect(0, 0, split, height)
        right_half = QRect(split, 0, width - split, height)
        outer, inner = (left_half, right_half) if self.left else (right_half, left_half)
        with QPainter(self) as painter:
            painter.save()
            painter.setClipRect(outer)
            painter.drawPixmap(0 if self.left else SLANT, 0, surface)
            painter.restore()
            painter.save()
            painter.setClipRect(inner)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.translate(SLANT, 0)
            painter.shear(-SLANT / (height - 1), 0)
            painter.drawPixmap(0, 0, surface)
            painter.restore()

            label = QStyleOptionButton(option)
            label.rect = style.subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
            label.rect.translate(-SLANT // 4 if self.left else SLANT // 4, 0)
            style.drawControl(QStyle.ControlElement.CE_PushButtonLabel, label, painter, self)
            if option.state & QStyle.StateFlag.State_HasFocus:
                focus = QStyleOptionFocusRect()
                focus.initFrom(self)
                focus.rect = style.subElementRect(QStyle.SubElement.SE_PushButtonFocusRect, option, self)
                if self.left:
                    focus.rect.adjust(0, 0, -SLANT, 0)
                else:
                    focus.rect.adjust(SLANT, 0, 0, 0)
                style.drawPrimitive(QStyle.PrimitiveElement.PE_FrameFocusRect, focus, painter, self)


class ExportButtons(QWidget):
    def __init__(self):
        super().__init__()
        self.save_image = ExportButton(True, self)
        self.export_code = ExportButton(False, self)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        first, second = self.save_image.sizeHint(), self.export_code.sizeHint()
        return QSize(first.width() + second.width() - OVERLAP, max(first.height(), second.height()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.position_buttons()

    def position_buttons(self):
        first_width = self.save_image.sizeHint().width()
        self.save_image.setGeometry(0, 0, first_width, self.height())
        self.export_code.setGeometry(first_width - OVERLAP, 0,
                                     self.width() - first_width + OVERLAP, self.height())

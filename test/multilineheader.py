from PySide6.QtWidgets import QTreeView, QHeaderView, QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QTextOption
import sys

class MultiLineHeader(QHeaderView):
    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.setDefaultAlignment(Qt.AlignCenter)

    def paintSection(self, painter, rect, logicalIndex):
        text = self.model().headerData(logicalIndex, self.orientation(), Qt.DisplayRole)
        if not text:
            return super().paintSection(painter, rect, logicalIndex)

        painter.save()
        painter.setRenderHint(QPainter.TextAntialiasing)
        option = QTextOption(Qt.AlignCenter)
        option.setWrapMode(QTextOption.WordWrap)
        painter.drawText(rect, text, option)
        painter.restore()

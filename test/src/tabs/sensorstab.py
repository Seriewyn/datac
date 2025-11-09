from PySide6.QtWidgets import QWidget, QVBoxLayout, QTreeView, QAbstractItemView
from PySide6.QtTest import QAbstractItemModelTester
from PySide6.QtGui import QShowEvent
from pathlib import Path
from models.treemodel import TreeModel

class SensorsTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.view = QTreeView()
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setAnimated(False)
        self.view.setAllColumnsShowFocus(True)
        layout.addWidget(self.view)
        self.model_loaded = False

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self.model_loaded:
            file = Path(__file__).resolve().parents[1] / "resources" / "default.txt"
            headers = ["Channels", "Enabled", "Name",
                       "Type", "Range", "Resolution",
                       "Enable scaling", "Gain", "Offset", "Label"
                    ]
            model = TreeModel(headers, file.read_text(), self)
            self.view.setModel(model)
            self.view.expandAll()
            for c in range(model.columnCount()):
                self.view.resizeColumnToContents(c)
            self.model_loaded = True


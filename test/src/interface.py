import sys
from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QTabWidget, QVBoxLayout, QLabel, QTableWidget, QTableWidgetItem, QPushButton, QTreeWidget, QTreeWidgetItem, QTreeView, QAbstractItemView
    )
from PySide6.QtTest import QAbstractItemModelTester
from PySide6.QtGui import QShowEvent
from treemodel import TreeModel
from pathlib import Path

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("Datac")
        self.setMinimumSize(700, 500)

        self.instruments = None
    
        # Tabs holder
        self.tabs = QTabWidget()

        self.tabs.addTab(self.device_tab(), "Device Setup")
        self.sensors_tab_widget = self.sensors_tab()
        # self.channelConfigTab = QWidget()
        # self.channelConfigLayout = QVBoxLayout(self.channelConfigTab)
        # self.channelConfigView = QTreeView()
        # self.channelConfigView.setAlternatingRowColors(True)
        # self.channelConfigView.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        # self.channelConfigView.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        # self.channelConfigView.setAnimated(False)
        # self.channelConfigView.setAllColumnsShowFocus(True)
        self.tabs.addTab(self.channelConfigTab, "Sensors")
        self.tabs.addTab(self.data_tab(), "Scan and Data")
        self.tabs.addTab(self.graph_tab(), "Graph")

        # Disable tabs at start
        self.tabs.setTabEnabled(1, False)
        self.tabs.setTabEnabled(2, False)
        self.tabs.setTabEnabled(3, False)

        self.setCentralWidget(self.tabs)

    def device_tab(self):
        def instruments_configuration():
            self.instruments = [
                    {"name": "Agilent 34970A",
                     "port": "ttyS0",
                     "baudrate": 115200,
                     "bytesize": 8,
                     "parity": "None",
                     "stopbits": 1,
                     "nbMaxCard": 3,
                     "nbChannelPerCard": 22,
                     },
                    {"name": "Agilent 99999A",
                     "port": "ttyS0",
                     "baudrate": 115200,
                     "bytesize": 8,
                     "parity": "None",
                     "stopbits": 1,
                     "nbMaxCard": 2,
                     "nbChannelPerCard": 5
                     },
                ]
            self.tabs.setTabEnabled(1, True)
            # self.populate_sensors_table()
            self.tabs.setTabEnabled(2, True)
            self.tabs.setTabEnabled(3, True)
        
        tab = QWidget()
        layout = QVBoxLayout()
        layout.addWidget(QLabel("Configure and connect to instruments"))

        # Button to complete instruments configuration
        completeButton = QPushButton("Configure instruments")
        completeButton.setCheckable(True)
        completeButton.clicked.connect(instruments_configuration)
        layout.addWidget(completeButton)
        tab.setLayout(layout)

        return tab

    def sensors_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.channelConfigView = QTreeView()
        self.channelConfigView.setAlternatingRowColors(True)
        self.channelConfigView.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.channelConfigView.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.channelConfigView.setAnimated(False)
        self.channelConfigView.setAllColumnsShowFocus(True)


        # headers = ["Channels", "Enabled", "Name", "Type", "Range", "Resolution", "Enable scaling", "Gain", "Offset", "Label"]
        # headers = ["Title", "Description"]
        # file = Path(__file__).parent / "default2.txt"
        # self.channelConfigModel = TreeModel(headers, file.read_text(), self)
        #
        # if "-t" in sys.argv:
        #     QAbstractItemModelTester(self.channelConfigModel, self)
        # self.channelConfigView.setModel(self.channelConfigModel)
        # self.channelConfigView.expandAll()from PySide6.QtGui import QShowEvent
        #
        # for column in range(self.channelConfigModel.columnCount()):
        #     self.channelConfigView.resizeColumnToContents(column)
        # self.channelConfigModelLoaded = True
        layout.addWidget(self.channelConfigView)
        tab.setLayout(layout)
        #
        # selection_model = self.channelConfigView.selectionModel()
        # selection_model.selectionChanged.connect(self.update_actions)
        #
        # self.update_actions()

        return tab

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not hasattr(self, "channelConfigModelLoaded"):
            file = Path(__file__).parent / "default.txt"

            self.channelConfigModel = TreeModel(["Title", "Description"], file.read_text(), self)
            if "-t" in sys.argv:
                QAbstractItemModelTester(self.channelConfigModel, self)

            self.channelConfigView.setModel(self.channelConfigModel)
            self.channelConfigView.expandAll()
            for column in range(self.channelConfigModel.columnCount()):
                self.channelConfigView.resizeColumnToContents(column)
            self.channelConfigModelLoaded = True

    #     self.channelConfigTable = QTableWidget()

    # def sensors_tab(self):
    #     tab = QWidget()
    #     layout = QVBoxLayout(tab)
    #
    #     self.channelConfigTable = QTableWidget()
    #     layout.addWidget(self.channelConfigTable)
    #     tab.setLayout(layout)
    #     return tab
    #
    # def populate_sensors_table(self):
    #     # Compute number of rows: 2 head rows + instruments row + card rows + channel rows
    #     nbRows = 2 + len(self.instruments)
    #     for instrument in self.instruments:
    #         nbRows += instrument["nbMaxCard"] * (instrument["nbChannelPerCard"] + 1)
    #
    #     nbCols = 10
    #     self.channelConfigTable.setRowCount(nbRows)
    #     self.channelConfigTable.setColumnCount(nbCols)
    #
    #     # Set header
    #     nbRowsForHeader = 2
    #
    #     # Set instruments
    #     self.channelConfigTable.setHorizontalHeaderLabels(["Name", "Hex Code", "Color"])
    #     for instrument in self.instruments:
    #         pass
    #         self.channelConfigTable.setSpan(nbRowsForHeader+1, 0, 1, nbCols)
    #         label = QTableWidgetItem(f"{instrument['name']}, port={instrument['port']}")
    #
    #         self.channelConfigTable.setItem(
    #                 nbRowsForHeader+1,
    #                 0,
    #                 label
    #             )

    def data_tab(self):
        tab = QWidget()
        return tab

    def graph_tab(self):
        tab = QWidget()
        return tab
    
    @Slot()
    def update_actions(self) -> None:
        selection_model = self.channelConfigView.selectionModel()
        has_selection: bool = not selection_model.selection().isEmpty()
        # self.remove_row_action.setEnabled(has_selection)
        # self.remove_column_action.setEnabled(has_selection)

        current_index = selection_model.currentIndex()
        has_current: bool = current_index.isValid()
        # self.insert_row_action.setEnabled(has_current)
        # self.insert_column_action.setEnabled(has_current)

        if has_current:
            self.channelConfigView.closePersistentEditor(current_index)
            msg = f"Position: ({current_index.row()},{current_index.column()})"
            if not current_index.parent().isValid():
                msg += " in top level"
            self.statusBar().showMessage(msg)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    # app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    app.exec()

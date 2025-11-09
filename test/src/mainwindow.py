from PySide6.QtWidgets import QMainWindow, QTabWidget
from tabs.devicetab import DeviceTab
from tabs.sensorstab import SensorsTab
from tabs.datatab import DataTab
from tabs.graphtab import GraphTab

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Datac")
        self.setMinimumSize(800, 600)

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        self.device_tab = DeviceTab(self)
        self.sensors_tab = SensorsTab(self)
        self.data_tab = DataTab(self)
        self.graph_tab = GraphTab(self, self.data_tab)

        self.tabs.addTab(self.device_tab, "Device Setup")
        self.tabs.addTab(self.sensors_tab, "Sensors")
        self.tabs.addTab(self.data_tab, "Scan and Data")
        self.tabs.addTab(self.graph_tab, "Graph")

        # Désactivation au démarrage
        for i in range(1, 4):
            self.tabs.setTabEnabled(i, False)


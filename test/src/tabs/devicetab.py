from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton

class DeviceTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        layout = QVBoxLayout()
        layout.addWidget(QLabel("Configure and connect to instruments"))

        self.button = QPushButton("Configure instruments")
        self.button.setCheckable(True)
        self.button.clicked.connect(self.on_configure)
        layout.addWidget(self.button)

        self.setLayout(layout)

    def on_configure(self):
        print("Instrument configuration done")
        parent = self.parentWidget().parentWidget()
        for i in range(1, 4):
            parent.setTabEnabled(i, True)


from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QToolButton, QMessageBox
from PySide6.QtCore import Qt, QTimer, Signal, QObject
from PySide6.QtGui import QIcon, QPixmap

from datetime import datetime
import csv

import numpy as np


class DataTab(QWidget):
    dataSignal = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)

        self.layout = QVBoxLayout()

        self.launchAcquisitionButton = QToolButton()
        self.launchAcquisitionState = True
        # self.launchAcquisitionButton.setCheckable(True)
        self.launchAcquisitionButton.clicked.connect(self._launchAcquisition)
        # launchAcquisitionButton.setArrowType(Qt.RightArrow)
        self.launchAcquisitionButton.setIcon(QIcon("resources/start.svg"))
        # launchAcquisitionButton.setStyleSheet("""
        #     QToolButton {
        #         color: black;
        #     }
        # """)
        self.layout.addWidget(self.launchAcquisitionButton)

        self.setLayout(self.layout)

    def _launchAcquisition(self):
        dataNames = ['Data 1']
        if self.launchAcquisitionState: # Button is not yet pressed
            self.launchAcquisitionState = False
            self.launchAcquisitionButton.setIcon(QIcon("resources/stop.svg"))
            tsleep = 5000

            self.data = [1]
            self.fp = open('output', 'w')
            self.fp.write(f"$t$;{dataNames[0]}\n")
            

            self.timer = QTimer(self)
            self.timer.timeout.connect(self._writeData)
            self.timer.start(tsleep)
        else:
            msg = QMessageBox(self)
            msg.setIconPixmap(QIcon("resources/warning.svg").pixmap(128, 128))
            msg.setWindowTitle("Warning")
            msg.setText("Stopping the data acquisition will interrupt data recording. Do you want to proceed?")
            msg.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            msg.setDefaultButton(QMessageBox.No)
            ret = msg.exec()
            match ret:
                case QMessageBox.Yes:
                    self.launchAcquisitionState = True
                    self.launchAcquisitionButton.setIcon(QIcon("resources/start.svg"))
                    self.timer.stop()
                    self.fp.close()
                case QMessageBox.No:
                    pass


    def _writeData(self):
        # TODO: faire une moyenne du temps de l'acquisition
        # mettre des garde fou contre le bug et autre ie pas de perte de donnée.
        t = datetime.now().strftime("%Y/%m/%d %H:%M:%S.%f")[:-3]
        self.data[0] += self.data[0] 
        self.fp.write(f"{t}")
        for d in self.data:
            self.fp.write(f"{d};")
        self.fp.write("\n")
        self.fp.flush()

        # Send signal to graph class
        self.dataSignal.emit([t, self.data])

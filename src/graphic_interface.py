import sys

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QWidget, QApplication, QLabel, QMainWindow, QMenu, QAction, QToolBar, QHBoxLayout, ApplicationWindow
from PyQt5.QtGui import QIcon
import resource_rc # File created manually with pyrcc5
from matplotlib.backends.backend_qtagg import FigureCanvas
from matplotlib.figure import Figure

import numpy as np
import time

class Window(QMainWindow):
    """Main Window."""
    def __init__(self, parent=None):
        """Initializer."""
        super().__init__(parent)
        self.setWindowTitle("Datac")
        self.resize(400, 200)

        self._main = QWidget()
        self.centralWidget = QHBoxLayout(self._main)
        #self.centralWidget.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
        #self.setCentralWidget(self.centralWidget)

        self._createActions()
        self._createMenuBar()
        self._createToolBars()
        self._embedCanvas()
    
    def _createMenuBar(self):
        menuBar = self.menuBar()

        # Creating menus using a QMenu object
        fileMenu = QMenu("&File", self)
        menuBar.addMenu(fileMenu)
        fileMenu.addAction(self.newAction)
        fileMenu.addAction(self.openAction)
        fileMenu.addAction(self.saveAction)
        fileMenu.addAction(self.exitAction)


        # Creating menus using a title
        editMenu = menuBar.addMenu("&Edit") 
        helpMenu = menuBar.addMenu("&Help")

    def _createActions(self):
        # Creating action using the first constructor
        self.newAction = QAction(self)
        self.newAction.setText("&New")

        # Creating actions using the second constructor
        self.openAction = QAction("&Open...", self)
        self.saveAction = QAction("&Save", self)
        self.exitAction = QAction("&Exit", self)
        self.copyAction = QAction("&Copy", self)
        self.pasteAction = QAction("&Paste", self)
        self.cutAction = QAction("C&ut", self)
        self.helpContentAction = QAction("&Help Content", self)
        self.aboutAction = QAction("&About", self)

        # Acquisition actions
        self.runAcquisitionAction = QAction(QIcon(":runAcquisition.svg"), "&Run", self)
        self.injectionAction = QAction("&Injection", self)

    def _createToolBars(self):
        # File toolbar
        acquisitionToolBar = self.addToolBar("Acquisition")
        acquisitionToolBar.addAction(self.runAcquisitionAction)
        acquisitionToolBar.addAction(self.injectionAction)
        # Edit toolbar
        editToolBar = QToolBar("Edit", self)
        self.addToolBar(editToolBar)
        editToolBar.addAction(self.copyAction)
        editToolBar.addAction(self.pasteAction)
        editToolBar.addAction(self.cutAction)

    def _embedCanvas(self):
        canvas = FigureCanvas(Figure(figsize=(5, 3)))
        self.centralWidget.addWidget(canvas)
        self._ax = canvas.figure.subplots()
        t = np.linspace(0, 10, 101)
        # Set up a Line2D.
        self._line, = self._ax.plot(t, np.sin(t + time.time()))
        self._timer = canvas.new_timer(50)
        self._timer.add_callback(self._updateCanvas)
        self._timer.start()

    def _updateCanvas(self):
        t = np.linspace(0, 10, 101)
        # Shift the sinusoid as a function of time.
        self._line.set_data(t, np.sin(t + time.time()))
        self._line.figure.canvas.draw()


    def openFile(self):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(fullpath))




if __name__ == "__main__":
    qapp = QApplication.instance()
    if not qapp:
        qapp = QApplication(sys.argv)

    app = ApplicationWindow()
    app.show()
    app.activateWindow()
    app.raise_()
    qapp.exec()


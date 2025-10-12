import sys
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QAction, QFileDialog,
    QVBoxLayout, QWidget, QHBoxLayout, QLabel
)
from PyQt5.QtCore import Qt, QTimer
from matplotlib.backends.backend_qt5agg import (
    FigureCanvasQTAgg as FigureCanvas,
    NavigationToolbar2QT as NavigationToolbar
)
import matplotlib.pyplot as plt
import numpy as np
import time

class DynamicGraph(QWidget):
    def __init__(self, legend_callback, parent=None):
        super().__init__(parent)
        self.legend_callback = legend_callback  # Callback to update the legend widget
        self.figure, self.ax = plt.subplots()
        self.canvas = FigureCanvas(self.figure)
        self.toolbar = NavigationToolbar(self.canvas, self)
        layout = QVBoxLayout()
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas)
        self.setLayout(layout)

        t = np.linspace(0, 10, 101)
        # Set up a Line2D.
        self._line, = self.ax.plot(t, np.sin(t + time.time()))
        self._timer = self.figure.canvas.new_timer(50)
        self._timer.add_callback(self.update_plot)
        self._timer.start()

    def update_plot(self):
        t = np.linspace(0, 10, 101)
        # Shift the sinusoid as a function of time.
        self._line.set_data(t, np.sin(t + time.time()))
        self._line.figure.canvas.draw()

class LegendWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout = QVBoxLayout()
        self.setLayout(self.layout)
        self.labels = {}

    def update_legend(self, curve_names):
        # Clear existing labels
        for label in self.labels.values():
            self.layout.removeWidget(label)
            label.deleteLater()

        self.labels = {}

        # Add labels dynamically based on curve names
        for name in curve_names:
            label = QLabel(name)
            self.layout.addWidget(label)
            self.labels[name] = label

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        # Central widget with dynamic graph and legend
        central_widget = QWidget()
        layout = QHBoxLayout()

        self.legend_widget = LegendWidget()
        self.graph_widget = DynamicGraph(self.legend_widget.update_legend)

        layout.addWidget(self.graph_widget, stretch=3)
        layout.addWidget(self.legend_widget, stretch=1)

        central_widget.setLayout(layout)
        self.setCentralWidget(central_widget)

        # Add the menu bar
        self.setup_menu_bar()

    def setup_menu_bar(self):
        menubar = self.menuBar()
        file_menu = menubar.addMenu("File")
        run_menu = menubar.addMenu("Run")
        help_menu = menubar.addMenu("Help")

        # File menu actions
        new_config_action = QAction("New Config", self)
        open_recent_action = QAction("Open recent...", self)
        open_action = QAction("Open", self)
        #new_config_action.triggered.connect(self.new_config)
        #open_recent_action.triggered.connect(self.open_recent)
        open_action.triggered.connect(self.open_file)
        file_menu.addAction(new_config_action)
        file_menu.addAction(open_recent_action)
        file_menu.addAction(open_action)

        # Run menu actions
        run_action = QAction("Run", self)
        inject_action = QAction("Inject", self)
        run_action.triggered.connect(self.run)
        inject_action.triggered.connect(self.inject)
        run_menu.addAction(run_action)
        run_menu.addAction(inject_action)

        # Help menu action
        help_datac_action = QAction("Help Datac", self)
        about_action = QAction("Version", self)
        help_datac_action.triggered.connect(self.open_help_file)
        about_action.triggered.connect(self.show_about_dialog)
        help_menu.addAction(help_datac_action)
        help_menu.addAction(about_action)

def show_about_dialog(self):
    # Use a try-except block for better debugging if the crash persists
    try:
        about_message = QMessageBox(self)
        about_message.setIcon(QMessageBox.Information)  # Optional: set an info icon
        about_message.setWindowTitle("About the Application")
        about_message.setText(
            "Dynamic Graph Application\n\n"
            "Version: 1.0.0\n\n"
            "This application dynamically updates a graph with real-time data and "
            "displays the graph's legend in a separate widget. It demonstrates the "
            "integration of PyQt5 and Matplotlib."
        )
        about_message.setStandardButtons(QMessageBox.Ok)
        about_message.exec_()
    except Exception as e:
        print(f"Error displaying About dialog: {e}")

    def open_help_file(self):
        pass

    def new_config(self):
        pass  # Action logic here

    def open_recent(self):
        pass  # Action logic here

    def open_file(self):
        file_dialog = QFileDialog(self)
        file_dialog.setFileMode(QFileDialog.ExistingFile)
        if file_dialog.exec_():
            selected_file = file_dialog.selectedFiles()[0]
            print(f"Selected file: {selected_file}")

    def run(self):
        pass  # Action logic here

    def inject(self):
        pass  # Action logic here

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


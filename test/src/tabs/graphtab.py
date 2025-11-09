from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QToolTip
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCursor
import pyqtgraph as pg
import numpy as np
import pandas as pd
import io

class GraphTab(QWidget):
    def __init__(self, data_tab, parent=None):
        super().__init__(parent)

        # Layout principal
        layout = QVBoxLayout(self)

        # Widget graphique
        self.plotWidget = pg.PlotWidget()
        layout.addWidget(self.plotWidget)

        # Label affichage des coordonnées (en bas)
        self.label = QLabel("x = ?, y = ?")
        layout.addWidget(self.label)

        # Configuration du graphique
        self.plotWidget.setLabel("bottom", "Temps", units="min")
        self.plotWidget.setLabel("left", "Amplitude", units="V")
        self.plotWidget.addLegend()

        # Tracé du graphe
        self.curve = self.plotWidget.plot(
            pen=pg.mkPen(color="yellow", width=2),
            name="Signal"
        )

        # Marqueur rond sur le point le plus proche de la souris
        self.scatter = pg.ScatterPlotItem(size=10, brush=pg.mkBrush("red"))
        self.plotWidget.addItem(self.scatter)

        # Crosshair (facultatif)
        self.vLine = pg.InfiniteLine(angle=90, movable=False, pen='gray')
        self.hLine = pg.InfiniteLine(angle=0, movable=False, pen='gray')
        self.plotWidget.addItem(self.vLine, ignoreBounds=True)
        self.plotWidget.addItem(self.hLine, ignoreBounds=True)

        # Timer pour mise à jour du graphe
        # self.timer = QTimer(self)
        # self.timer.timeout.connect(self.updateGraph)
        # self.timer.start(50)  # 20 FPS
        data_tab.dataSignal.connect(self.updateGraph)

        # Connexion souris
        self.plotWidget.scene().sigMouseMoved.connect(self._mouseMoved)
        self.plotWidget.scene().sigMouseClicked.connect(self._mouseClicked)

    def updateGraph(self, dataSignal):
        """Met à jour la courbe pour simuler une acquisition"""
        file = 'output'
        fmt_time = "minute"
        try:
            # Open file
            # with open(file, 'r') as fp:
            #     content = fp.read()
            # df = pd.read_csv(io.StringIO(content), delimiter=';')
            #
            # if "$t$" not in df.columns:
            #     raise ValueError("The data file must contain a '$t$' column for time data.")
            
            # Data treatment
            # t = pd.to_datetime(df["$t$"], format="%Y/%m/%d %H:%M:%S.%f")
            match fmt_time.lower():
                case "second" | "sec":
                    t = (t - t[0]).dt.total_seconds().to_numpy().astype(float)
                    tunit = ' (s)'
                case "minute" | "min":
                    t = (t - t[0]).dt.total_seconds().to_numpy().astype(float) / 60.
                    tunit = ' (min)'
                case "hour":
                    t = (t - t[0]).dt.total_seconds().to_numpy().astype(float) / 3600.
                    tunit = ' (h)'
                case "day":
                    t = (t - t[0]).dt.total_seconds().to_numpy().astype(float) / 86400.
                    tunit = ' (days)'
                case "date":
                    raise ValueError("Time format 'date' is currently not supported.")
                case _:
                    t = (t - t[0]).dt.total_seconds().to_numpy().astype(float) / 60.
                    tunit = ' (min)'
                    print("Bad time format. Fallback to minute.")
            
            data = df.iloc[:, 1:].to_numpy().astype(float)
            
            # Vectorized scaling: Calculate the scale factors
            max_val = np.max(np.abs(data), axis=0)
            max_val[max_val == 0] = 1 # Avoid log10(0)
            scale = np.floor(np.log10(max_val))
            data /= 10**scale

             # Create labels
            tlabel = df.columns[0] + tunit
            n = len(df.columns)
            dlabel = [f'{df.columns[i]}$\\times 10^{{{int(scale[i-1])}}}$' for i in range(1, n)]
            
            # return t, data, tlabel, dlabel

            for d in data:
                    self.curve.setData(t, d)
        except FileNotFoundError:
            print(f"Error: The file '{file}' was not found.")
            raise
        except ValueError as ve:
            print(f"ValueError: {ve}")
            raise
        except Exception as e:
            print(f"An unexpected error occurred: {e}")
            raise

    def _mouseMoved(self, pos):
        """Affiche tooltip + marqueur sur le point le plus proche"""
        vb = self.plotWidget.getPlotItem().vb
        mousePoint = vb.mapSceneToView(pos)

        x = mousePoint.x()
        y = mousePoint.y()

        # Mettre à jour crosshair
        self.vLine.setPos(x)
        self.hLine.setPos(y)

        # Trouver le point le plus proche
        idx = (np.abs(self.x - x)).argmin()
        nearest_x, nearest_y = self.x[idx], np.sin(self.x[idx] + self.phase)

        # Afficher le point (rond)
        self.scatter.setData([nearest_x], [nearest_y])

        # Tooltip flottant
        QToolTip.showText(
            QCursor.pos(),
            f"({nearest_x:.2f}, {nearest_y:.2f})",
            self,
        )

        # Affichage dans le label
        self.label.setText(f"x = {nearest_x:.2f} | y = {nearest_y:.2f}")

    def _mouseClicked(self, event):
        """Sélection d'un point au clic"""
        if event.button() == Qt.LeftButton:
            pos = event.scenePos()
            vb = self.plotWidget.getPlotItem().vb
            mousePoint = vb.mapSceneToView(pos)

            x = mousePoint.x()
            idx = (np.abs(self.x - x)).argmin()

            print(f"✅ Point sélectionné: x={self.x[idx]:.3f}")


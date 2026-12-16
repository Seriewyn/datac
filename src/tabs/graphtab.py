from array import array
from bisect import bisect_left, bisect_right
import csv
from dataclasses import dataclass, field
from io import StringIO
import logging
from math import ceil, floor, isfinite, log10, ulp
from pathlib import Path
from time import monotonic

import numpy as np
import pyqtgraph as pg
from pyqtgraph.exporters import Exporter
from PySide6.QtCore import (
    QCoreApplication, QEvent, QIODevice, QMarginsF, QObject, QPointF, QRunnable,
    QRectF, QSaveFile, QSettings, QSignalBlocker, QSize, QSizeF, QThreadPool,
    Qt, QTimer, Signal, Slot,
)
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QKeySequence, QMouseEvent, QPageLayout, QPageSize, QPainter, QPalette, QPdfWriter, QPen, QShortcut
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel,
    QGraphicsEllipseItem, QGraphicsItem, QMenu,
    QFormLayout, QGraphicsView, QTableWidget, QTableWidgetItem, QToolButton,
    QVBoxLayout, QWidget, QWidgetAction,
)

from acquisition.files import acquisition_export_filename, acquisition_snapshot, channel_display_name
from ui.appearance import DARK_BACKGROUND, LIGHT_BACKGROUND, action_icon
from ui.export_buttons import ExportButtons
from ui.file_dialog import choose_file, confirm_file_replacement
from ui.graph_opengl import hardware_viewport
from ui.timing_spin_box import TimingSpinBox
from acquisition.graph_script import write_graph_script
from preferences import (
    GRAPH_SCALE_MODE_KEY, GRAPH_SCALE_MODES, decimal_locale, dialog_directory, display_decimal,
    graph_scale_mode, remember_dialog_directory,
)
from tabs.color_picker import CurveColorMenu, color_swatch
from tabs.graph_legend import GRAPH_TEXT_SIZE, GraphLegend
from tabs.math_text import ChannelNameDelegate, ChannelTooltip, matplotlib_label
from tabs.plot_curve import GraphCurve
from tabs.plot_detail import (
    CurveSamples, SampleOverview, average_plot_samples, normalize_samples, prepare_plot_samples,
    reference_samples,
)
from tabs.table_style import is_edit_enter, style_table

from localization import TIME_UNITS, bind_choices, bind_text, current_language, tr
from ui.messages import MessageBox


AXIS_LABEL_SIZE = f"{GRAPH_TEXT_SIZE + 1}px"
PLOT_BORDER_WIDTH = 16
MARKER_SIZE = 7
CURVE_WIDTH = 1
ALARM_RED = "#f04444"
ALARM_BORDER = "#8b2028"
GRAPH_SAMPLE_BUDGET = 24_000
MIN_SAMPLES_PER_CURVE = 128
LIVE_TIME_PADDING = 0.5


DEFAULT_COLORS = (
    ("Blue", "#1f77b4"), ("Orange", "#ff7f0e"), ("Green", "#2ca02c"),
    ("Red", "#d62728"), ("Purple", "#9467bd"), ("Brown", "#8c564b"),
    ("Pink", "#e377c2"), ("Gray", "#7f7f7f"), ("Olive", "#bcbd22"),
    ("Cyan", "#17becf"),
)
COLORS = (*DEFAULT_COLORS,
    ("White", "#ffffff"), ("Pearl gray", "#e7e7e7"), ("Silver", "#c0c0c0"),
    ("Slate gray", "#708090"), ("Charcoal", "#36454f"), ("Black", "#000000"),
    ("Ice blue", "#d9efff"), ("Sky blue", "#87ceeb"), ("Cornflower blue", "#6495ed"),
    ("Royal blue", "#4169e1"), ("Deep blue", "#0047ab"), ("Navy", "#000080"),
    ("Turquoise", "#40e0d0"), ("Teal", "#008080"), ("Mint", "#98ff98"),
    ("Lime", "#a3d900"), ("Forest green", "#228b22"), ("Pine green", "#014421"),
    ("Lemon yellow", "#fff44f"), ("Gold", "#ffbf00"), ("Peach", "#ffb07c"),
    ("Coral", "#ff6f61"), ("Burgundy", "#800020"), ("Magenta", "#ff00ff"),
    ("Lavender", "#b39ddb"), ("Violet", "#7f00ff"),
)
MARKERS = (
    ("Circle", "o"), ("Square", "s"), ("Triangle", "t"), ("Diamond", "d"),
    ("Cross", "x"), ("Plus", "+"), ("Star", "star"), ("None", None),
)
LINE_STYLES = (
    ("Solid", Qt.PenStyle.SolidLine), ("Dashed", Qt.PenStyle.DashLine),
    ("Dotted", Qt.PenStyle.DotLine), ("Dash-dot", Qt.PenStyle.DashDotLine),
)
ASPECT_RATIOS = {
    "auto": None,
    "16:9": 16 / 9,
    "3:2": 3 / 2,
    "4:3": 4 / 3,
    "1:1": 1.0,
    "3:4": 3 / 4,
    "9:16": 9 / 16,
}
IMAGE_FILTERS = {
    "PNG image (*.png)": ".png",
    "JPEG image (*.jpg *.jpeg)": ".jpg",
    "PDF document (*.pdf)": ".pdf",
    "SVG image (*.svg)": ".svg",
}
IMAGE_DIRECTORY = "graph/last_export_directory"
PYTHON_DIRECTORY = "graph/last_python_directory"
SUPERSCRIPTS = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
MPL_LINE_STYLES = {
    Qt.PenStyle.SolidLine: "-", Qt.PenStyle.DashLine: "--",
    Qt.PenStyle.DotLine: ":", Qt.PenStyle.DashDotLine: "-.",
}
MPL_MARKERS = {None: None, "o": "o", "s": "s", "t": "v", "d": "D",
               "x": "x", "+": "+", "star": "*"}


class PlotPreparationSignals(QObject):
    finished = Signal(object)


class PreparePlot(QRunnable):
    """Prepare numeric coordinates for one display update on the graph's worker."""

    def __init__(self, windows, average_window):
        super().__init__()
        self.windows = windows
        self.average_window = average_window
        self.signals = PlotPreparationSignals()

    def run(self):
        try:
            coordinates = prepare_plot_samples(self.windows, self.average_window)
        except Exception:
            logging.getLogger(__name__).exception("Could not prepare graph samples")
            coordinates = None
        self.signals.finished.emit(coordinates)


@dataclass
class GraphSeries:
    """Keep a curve, its channel metadata and the samples used to compute its scale."""
    instrument: str
    number: int
    name: str
    unit: str
    curve: pg.PlotDataItem
    values: array = field(default_factory=lambda: array("d"))
    channel_offsets: array | None = None
    sampled_indices: array | None = None
    sampled_values: array | None = None
    resumed_indices: array = field(default_factory=lambda: array("q"))
    peak: float = 0.0
    minimum: float = np.inf
    maximum: float = -np.inf
    exponent: int = 0
    scale_y: float = 1.0
    reference_y: float = 0.0
    reference_fitted: bool = False
    overview: SampleOverview = field(default_factory=SampleOverview)
    history_key: tuple | None = None
    tail: GraphCurve | None = None

    @property
    def factor(self):
        """Format the scale factor with a superscript when needed."""
        if self.exponent == 0:
            return "×1"
        return "×10" if self.exponent == 1 else "×10" + str(self.exponent).translate(SUPERSCRIPTS)

    @property
    def label(self):
        """Prefer the channel name and otherwise combine instrument alias and channel number."""
        return channel_display_name(self.instrument, self.number, self.name)


class DecimalAxis(pg.AxisItem):
    """Draw axis ticks with the selected graph decimal separator."""
    def __init__(self, orientation, separator):
        """Store the separator before initializing the axis graphics item."""
        self.separator = separator
        super().__init__(orientation)
        font = QFont()
        font.setPixelSize(GRAPH_TEXT_SIZE)
        self.setTickFont(font)

    def tickStrings(self, values, scale, spacing):
        """Format the automatic tick labels using the graph separator."""
        labels = super().tickStrings(values, scale, spacing)
        return [display_decimal(label, self.separator) for label in labels]

    def set_decimal_separator(self, separator):
        """Update the separator and invalidate cached axis graphics."""
        self.separator = separator
        self.picture = None
        self.update()


class TimeAxis(DecimalAxis):
    """Keep the label at the start of the time axis visible."""

    def boundingRect(self):
        """Allow the first label to extend left of its tick."""
        label_overhang = 3 * GRAPH_TEXT_SIZE
        return super().boundingRect().adjusted(-label_overhang, 0, 0, 0)


class GraphTable(QTableWidget):
    """Edit visibility and the style of selected curves."""
    VISIBILITY_COLUMN = 4
    MARKER_COLUMN = 6
    LINE_STYLE_COLUMN = 7
    SCALE_Y_COLUMN = 8
    REFERENCE_Y_COLUMN = 9
    STYLE_COLUMNS = (MARKER_COLUMN, LINE_STYLE_COLUMN)

    def connect_style_combo(self, combo, row, column):
        combo.installEventFilter(self)
        combo.activated.connect(lambda choice: self._apply_style_choice(row, column, choice))

    def _style_combo(self, row, column):
        return self.cellWidget(row, column).findChild(QComboBox)

    def _apply_style_choice(self, row, column, choice):
        source = self.model().index(row, column)
        if self.selectionModel().isSelected(source):
            for index in self.selectedIndexes():
                if index.column() == column and index.row() != row:
                    self._style_combo(index.row(), column).setCurrentIndex(choice)

    def eventFilter(self, watched, event):
        if isinstance(watched, QComboBox):
            if (event.type() == QEvent.Type.KeyPress and not is_edit_enter(event)
                    and self._handle_shortcut(event)):
                return True
            if (event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
                    and event.button() == Qt.MouseButton.LeftButton):
                position = watched.mapTo(self.viewport(), event.position().toPoint())
                modifiers = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
                if event.modifiers() & modifiers:
                    # Let the table handle Ctrl/Shift selection over the embedded control.
                    forwarded = QMouseEvent(event.type(), QPointF(position), event.globalPosition(),
                                            event.button(), event.buttons(), event.modifiers())
                    QApplication.sendEvent(self.viewport(), forwarded)
                    return True
                if event.type() == QEvent.Type.MouseButtonPress:
                    index = self.indexAt(position)
                    if index.isValid() and not self.selectionModel().isSelected(index):
                        self.setCurrentIndex(index)
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        index = self.currentIndex()
        if (is_edit_enter(event) and index.column() in (self.SCALE_Y_COLUMN, self.REFERENCE_Y_COLUMN)
                and index.flags() & Qt.ItemFlag.ItemIsEditable):
            self.edit(index)
            return
        if not self._handle_shortcut(event):
            super().keyPressEvent(event)

    def _handle_shortcut(self, event):
        checked = is_edit_enter(event)
        reset = event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
        indexes = self.selectedIndexes()
        styles = sorted((index.row(), index.column()) for index in indexes
                        if index.column() in self.STYLE_COLUMNS)
        if styles and event.matches(QKeySequence.StandardKey.Copy):
            self._copy_styles(styles)
        elif styles and event.matches(QKeySequence.StandardKey.Paste):
            try:
                self._paste_styles(styles)
            except (csv.Error, ValueError) as exc:
                MessageBox.warning(self, tr("Cannot paste CSV"), str(exc))
        elif reset or checked:
            for index in indexes:
                row, column = index.row(), index.column()
                if reset and column in self.STYLE_COLUMNS:
                    self._style_combo(row, column).setCurrentIndex(0)
                elif column == self.VISIBILITY_COLUMN:
                    container = self.cellWidget(row, column)
                    checkbox = container.findChild(QCheckBox)
                    if checkbox.isEnabled():
                        checkbox.setChecked(checked)
        else:
            return False
        event.accept()
        return True

    @staticmethod
    def _clipboard_separator():
        return QSettings("DATAC", "DATAC").value("clipboard/csv_separator", ";", type=str)

    def _copy_styles(self, cells):
        selected = set(cells)
        columns = range(min(column for _, column in cells), max(column for _, column in cells) + 1)
        output = StringIO(newline="")
        writer = csv.writer(output, delimiter=self._clipboard_separator())
        for row in range(cells[0][0], cells[-1][0] + 1):
            writer.writerow(self._style_combo(row, column).currentText() if (row, column) in selected else ""
                            for column in columns)
        QApplication.clipboard().setText(output.getvalue())

    def _paste_styles(self, cells):
        source = StringIO(QApplication.clipboard().text(), newline="")
        rows = list(csv.reader(source, delimiter=self._clipboard_separator(), strict=True))
        first_row, first_column = cells[0]
        if len(rows) == 1 and len(rows[0]) == 1:
            targets = [(row, column, rows[0][0]) for row, column in cells if column == first_column]
        else:
            targets = [(row, column, text) for row, values in enumerate(rows, start=first_row)
                       for column, text in enumerate(values, start=first_column)]
        updates = []
        for row, column, text in targets:
            if not text.strip():
                continue
            if row >= self.rowCount() or column not in self.STYLE_COLUMNS:
                raise ValueError(tr("The CSV selection does not fit in the table."))
            combo = self._style_combo(row, column)
            choices = MARKERS if column == self.MARKER_COLUMN else LINE_STYLES
            text = text.strip().casefold()
            choice = next((index for index, (label, _) in enumerate(choices)
                           if text in (label.casefold(), combo.itemText(index).casefold())), None)
            if choice is None:
                raise ValueError(tr('Invalid {column} value "{value}" on channel {channel}.',
                                    column=self.horizontalHeaderItem(column).text(), value=text,
                                    channel=self.item(row, 1).text()))
            updates.append((combo, choice))
        for combo, choice in updates:
            combo.setCurrentIndex(choice)


class GraphViewBox(pg.ViewBox):
    """Keep the selected rectangle's data limits and dispatch curve context menus."""
    zoom_drag_active = Signal(bool)

    def __init__(self, curve_at, show_curve_menu, move_reference_curve):
        self.sample_bounds = None
        self.time_window_bounds = None
        super().__init__()
        self.curve_at = curve_at
        self.show_curve_menu = show_curve_menu
        self.move_reference_curve = move_reference_curve
        self.reference_mode = False
        self.dragged_curve = None
        self.zoom_drag_cancelled = False
        self.zoom_outline = QColor("#2363ab")
        self.context_actions = ()

    def updateAutoRange(self):
        window = self.time_window_bounds
        follow_time = window is not None and self.state["autoRange"][0]
        if self.sample_bounds is None:
            if not follow_time:
                super().updateAutoRange()
                return
            # Keep Y auto-ranging independent from the buffered time range.
            previous = self.state["autoRange"][0]
            self.state["autoRange"][0] = False
            try:
                super().updateAutoRange()
            finally:
                self.state["autoRange"][0] = previous
            if tuple(self.targetRange()[0]) != window:
                self.setRange(xRange=window, padding=0, disableAutoRange=False)
            return
        self._autoRangeNeedsUpdate = False
        bounds = (window, self.sample_bounds[1]) if follow_time else self.sample_bounds
        ranges = {axis: limits for axis, limits, auto, current in zip(
            ("xRange", "yRange"), bounds, self.autoRangeEnabled(), self.targetRange(),
        ) if auto and limits is not None and tuple(current) != limits}
        if ranges:
            self.setRange(**ranges, padding=0, disableAutoRange=False)

    def updateScaleBox(self, start, end):
        super().updateScaleBox(start, end)
        box = self.rbScaleBox
        if box.pen().color() != self.zoom_outline:
            box.setPen(pg.mkPen(self.zoom_outline, width=2))
            fill = QColor(self.zoom_outline)
            fill.setAlpha(48)
            box.setBrush(fill)

    def mouseDragEvent(self, event, axis=None):
        rectangular_zoom = (
            axis is None and self.state["mouseMode"] == self.RectMode
            and event.button() == Qt.MouseButton.LeftButton
        )
        if self.reference_mode and axis is None and not rectangular_zoom and event.button() == Qt.MouseButton.LeftButton:
            if event.isStart():
                self.dragged_curve = self.curve_at(event.buttonDownScenePos())
            if self.dragged_curve is not None:
                curve = self.dragged_curve
                previous = self.mapSceneToView(event.lastScenePos()).y()
                current = self.mapSceneToView(event.scenePos()).y()
                if event.isFinish():
                    self.dragged_curve = None
                self.move_reference_curve(curve, current - previous, event.isStart(), event.isFinish())
                event.accept()
                return
        if rectangular_zoom and event.isStart():
            self.zoom_drag_cancelled = False
            self.zoom_drag_active.emit(True)
        if rectangular_zoom and event.isFinish():
            self.zoom_drag_active.emit(False)
        if rectangular_zoom and self.zoom_drag_cancelled:
            if event.isFinish():
                self.zoom_drag_cancelled = False
            event.accept()
            return
        super().mouseDragEvent(event, axis)

    def cancel_zoom_drag(self):
        """Hide the rectangle and ignore the rest of the current left-button drag."""
        self.zoom_drag_cancelled = True
        self.rbScaleBox.hide()
        self.zoom_drag_active.emit(False)

    def showAxRect(self, rect, **kwargs):
        kwargs.setdefault("padding", 0)
        super().showAxRect(rect, **kwargs)

    def raiseContextMenu(self, event):
        curve = self.curve_at(event.scenePos())
        if curve is None:
            for action in self.context_actions:
                action.setVisible(True)
            self.menu.popup(event.screenPos().toPoint())
        else:
            self.show_curve_menu(curve, event.screenPos().toPoint())


class GraphPlotItem(pg.PlotItem):
    """Keep the average of visible traces separate from its input curves."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.prepared_average = False
        self.average_curve = GraphCurve(pen=self.avgPen, antialias=False)
        self.average_curve.setZValue(100)
        self.average_curve.hide()
        self.getViewBox().addItem(self.average_curve)
        self.ctrl.avgParamList.hide()
        self.ctrl.forgetTracesCheck.hide()
        self.ctrl.maxTracesCheck.hide()
        self.ctrl.maxTracesSpin.hide()

    def avgToggled(self, enabled):
        if not enabled:
            self.average_curve.hide()

    def addAvgCurve(self, curve):
        """Defer recomputing until the graph has updated all the input curves."""

    def recomputeAverages(self):
        if not self.ctrl.averageGroup.isChecked():
            self.average_curve.hide()
        elif not self.prepared_average:
            curves = (curve.getData() for curve in self.curves if curve.isVisible())
            self.show_average(average_plot_samples(curves))

    def show_average(self, coordinates):
        if coordinates is None or not self.ctrl.averageGroup.isChecked():
            self.average_curve.hide()
            self.average_curve.clear()
        else:
            self.average_curve.set_prepared_data(*coordinates, screen_prepared=self.prepared_average)
            self.average_curve.show()


def space_graph_menu(menu, palette):
    """Apply the graph's theme and pad actions and embedded controls."""
    role = QPalette.ColorRole
    background = palette.color(role.Window).name()
    text = palette.color(role.WindowText).name()
    disabled = palette.color(QPalette.ColorGroup.Disabled, role.WindowText).name()
    selection = palette.color(role.Highlight).name()
    selected_text = palette.color(role.HighlightedText).name()
    menu.setPalette(palette)
    menu.setStyleSheet(f"""
        QMenu {{ padding: 6px; background-color: {background}; }}
        QMenu::item {{ padding: 5px 28px 5px 12px; color: {text}; }}
        QMenu::item:selected {{ background-color: {selection}; color: {selected_text}; }}
        QMenu::item:disabled {{ color: {disabled}; }}
    """)
    menu.setMinimumWidth(225)
    for action in menu.actions():
        if action.menu() is not None:
            space_graph_menu(action.menu(), palette)
        elif isinstance(action, QWidgetAction):
            panel = action.defaultWidget()
            if panel is not None and panel.layout() is not None:
                layout = panel.layout()
                layout.setContentsMargins(14, 12, 14, 12)
                layout.invalidate()
                panel.setMinimumWidth(max(260, panel.minimumSizeHint().width()))


class MeasuredPlotWidget(pg.PlotWidget):
    """Count completed graph paints independently of incoming samples."""

    def __init__(self, **options):
        self.paints = 0
        super().__init__(**options)

    def paintEvent(self, event):
        super().paintEvent(event)
        self.paints += 1


class PlotArea(QWidget):
    """Fit the plot around a width-to-height ratio for its data rectangle."""

    def __init__(self, plot, *, show_fps=False):
        super().__init__()
        self.plot = plot
        self.plot.setParent(self)
        self.view = plot.getViewBox()
        self.ratio = None
        self.fit_timer = QTimer(self, singleShot=True)
        self.fit_timer.timeout.connect(self._fit_plot)
        self.view.geometryChanged.connect(self._schedule_fit)
        self.fps_label = None
        if show_fps:
            self.fps_label = QLabel("0 FPS", self)
            self.fps_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.fps_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.fps_label.setAutoFillBackground(True)
            self.fps_label.setFixedWidth(self.fps_label.fontMetrics().horizontalAdvance("0000 FPS") + 12)
            self.fps_label.adjustSize()
            self.fps_label.raise_()
            self.fps_timer = QTimer(self, interval=1000)
            self.fps_timer.timeout.connect(self._update_fps)

    def showEvent(self, event):
        super().showEvent(event)
        if self.fps_label is not None:
            self.plot.paints = 0
            self.fps_since = monotonic()
            self.fps_label.setText("0 FPS")
            self.fps_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        if self.fps_label is not None:
            self.fps_timer.stop()

    def _update_fps(self):
        now = monotonic()
        fps = self.plot.paints / (now - self.fps_since)
        self.plot.paints = 0
        self.fps_since = now
        self.fps_label.setText(f"{fps:.1f} FPS" if fps else "0 FPS")

    def minimumSizeHint(self):
        return self.plot.minimumSizeHint()

    def set_ratio(self, ratio):
        self.ratio = ratio
        self._fit_plot()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_plot()

    def _schedule_fit(self):
        if self.ratio is not None:
            self.fit_timer.start()

    def _fit_plot(self):
        width, height = self.width(), self.height()
        if self.ratio is not None:
            # Axes and legend occupy their usual space outside the data rectangle.
            horizontal_margin = max(0, round(self.plot.width() - self.view.width()))
            vertical_margin = max(0, round(self.plot.height() - self.view.height()))
            data_width = max(1, width - horizontal_margin)
            data_height = max(1, height - vertical_margin)
            width = min(width, round(data_height * self.ratio) + horizontal_margin)
            height = min(height, round(data_width / self.ratio) + vertical_margin)
        self.plot.setGeometry((self.width() - width) // 2, (self.height() - height) // 2,
                              width, height)
        if self.fps_label is not None:
            self.fps_label.move(self.plot.x() + width - self.fps_label.width() - 8, self.plot.y() + 8)


class GraphTab(QWidget):
    """Plot recorded or live channel data and manage presentation and exports."""
    def __init__(self, data_tab, parent=None, *, use_opengl=True, show_fps=False):
        """Build the plot, channel controls and legend, then connect acquisition signals."""
        super().__init__(parent)
        self.data_tab = data_tab
        self.settings = QSettings("DATAC", "DATAC")
        self.graph_language = self._preferred_graph_language()
        self.decimal_separator = "," if self.graph_language == "fr" else "."

        page = QHBoxLayout(self)
        self._page_layout = page
        page.addStretch(1)
        content = QWidget()
        layout = QVBoxLayout(content)
        self._graph_layout = layout
        page.addWidget(content, stretch=18)
        page.addStretch(1)

        view = GraphViewBox(self._curve_at, self._show_curve_menu, self._move_reference_curve)
        self.reference_line = pg.InfiniteLine(pos=0, angle=0)
        self.reference_line.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.reference_line.setZValue(-1)
        self.reference_line.hide()
        view.addItem(self.reference_line, ignoreBounds=True)
        self._default_x_min = view.state["limits"]["xLimits"][0]
        cancel_zoom = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        cancel_zoom.setEnabled(False)
        cancel_zoom.activated.connect(view.cancel_zoom_drag)
        view.zoom_drag_active.connect(cancel_zoom.setEnabled)
        plot = GraphPlotItem(viewBox=view, axisItems={
            "bottom": TimeAxis("bottom", self.decimal_separator),
            "left": DecimalAxis("left", self.decimal_separator),
        })
        plot_widget_class = MeasuredPlotWidget if show_fps else pg.PlotWidget
        self.plotWidget = plot_widget_class(plotItem=plot)
        if use_opengl and (viewport := hardware_viewport()) is not None:
            viewport.unavailable.connect(self._use_raster_viewport, Qt.ConnectionType.QueuedConnection)
            self.plotWidget.setViewport(viewport)
            self.plotWidget.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        plot_frame = QWidget()
        plot_layout = QVBoxLayout(plot_frame)
        plot_layout.setContentsMargins(12, 12, 12, 12)
        tools = QHBoxLayout()
        self.reset_button = bind_text(QToolButton(), "Reset plot view", "setToolTip")
        bind_text(self.reset_button, "Reset plot view", "setAccessibleName")
        self.reset_button.clicked.connect(self._reset_view)
        tools.addWidget(self.reset_button)
        self.expand_button = QToolButton()
        self.expand_button.setCheckable(True)
        self.zoom_button = bind_text(QToolButton(), "Zoom", "setToolTip")
        bind_text(self.zoom_button, "Zoom", "setAccessibleName")
        self.zoom_button.setCheckable(True)
        self.zoom_button.clicked.connect(
            lambda checked: view.setMouseMode(view.RectMode if checked else view.PanMode)
        )
        tools.addWidget(self.zoom_button)
        self.highlight_button = bind_text(QToolButton(), "Curve highlighting", "setAccessibleName")
        self.highlight_button.setCheckable(True)
        self.highlight_button.setChecked(self.settings.value("graph/highlight_curves", False, type=bool))
        self.highlight_button.toggled.connect(self._set_hover_highlighting)
        self._update_highlight_tooltip()
        tools.addWidget(self.highlight_button)
        tools.addWidget(self.expand_button)
        plot_layout.addLayout(tools)
        self.plot_area = PlotArea(self.plotWidget, show_fps=show_fps)
        plot_layout.addWidget(self.plot_area, stretch=1)
        layout.addWidget(plot_frame, stretch=1)
        plot.hideButtons()
        view.sigStateChanged.connect(self._sync_zoom_button)
        self._setup_plot_menu(plot)
        plot.setLimits(xMin=0)
        for side in ("top", "right"):
            plot.showAxis(side)
            plot.getAxis(side).setStyle(showValues=False, tickLength=0)
        plot.getAxis("top").setHeight(16)
        plot.getAxis("right").setWidth(PLOT_BORDER_WIDTH)
        for axis in ("bottom", "left"):
            plot.getAxis(axis).enableAutoSIPrefix(False)

        self.legend = GraphLegend()
        self.legend.curve_menu_requested.connect(self._show_curve_menu)
        plot.layout.addItem(self.legend, 4, 1)

        self.options_button = bind_text(QToolButton(), "Options", "setToolTip")
        bind_text(self.options_button, "Options", "setAccessibleName")
        self.options_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = view.menu
        menu.setParent(self.options_button, menu.windowFlags())
        self.axes_menu = QMenu(tr("Axes"), menu)
        self.appearance_menu = QMenu(tr("Appearance"), menu)
        axes_fields = QFormLayout()
        appearance_fields = QFormLayout()
        for submenu, fields in ((self.axes_menu, axes_fields), (self.appearance_menu, appearance_fields)):
            panel = QWidget()
            panel.setLayout(fields)
            action = QWidgetAction(submenu)
            action.setDefaultWidget(panel)
            submenu.addAction(action)
            menu.insertMenu(self._plot_option_actions[0][1], submenu)
        self.options_button.setMenu(menu)
        tools.addWidget(self.options_button)
        tools.addStretch()
        old_grid = self.settings.value("graph/grid", False, type=bool)
        plot.showGrid(
            x=self.settings.value("graph/grid_x", old_grid, type=bool),
            y=self.settings.value("graph/grid_y", old_grid, type=bool),
            alpha=self.settings.value("graph/grid_opacity", 128, type=int) / 255,
        )
        controls = plot.ctrl
        controls.xGridCheck.toggled.connect(self._save_grid_settings)
        controls.yGridCheck.toggled.connect(self._save_grid_settings)
        controls.gridAlphaSlider.valueChanged.connect(self._save_grid_settings)
        scale_label = bind_text(QLabel(), "Graph Y scale")
        self.scale_mode = QComboBox()
        bind_choices(self.scale_mode, GRAPH_SCALE_MODES)
        self.scale_mode.setCurrentIndex(self.scale_mode.findData(graph_scale_mode(self.settings)))
        self.scale_mode.currentIndexChanged.connect(self._set_scale_mode)
        scale_label.setBuddy(self.scale_mode)
        aspect_label = bind_text(QLabel(), "Aspect ratio")
        self.aspect_ratio = QComboBox()
        bind_choices(self.aspect_ratio, (("Auto" if ratio == "auto" else ratio, ratio)
                                         for ratio in ASPECT_RATIOS))
        saved_ratio = self.settings.value("graph/aspect_ratio", "auto", type=str)
        self.aspect_ratio.setCurrentIndex(max(0, self.aspect_ratio.findData(saved_ratio)))
        self.plot_area.set_ratio(ASPECT_RATIOS[self.aspect_ratio.currentData()])
        self.aspect_ratio.currentIndexChanged.connect(self._set_aspect_ratio)
        aspect_label.setBuddy(self.aspect_ratio)
        self.show_alarms = bind_text(QCheckBox(), "Show alarm markers")
        self.show_alarms.setChecked(self.settings.value("graph/show_alarms", True, type=bool))
        self.show_alarms.toggled.connect(self._set_show_alarms)
        time_label = bind_text(QLabel(), "Time unit")
        self.time_unit = QComboBox()
        bind_choices(self.time_unit, TIME_UNITS)
        saved_unit = self.settings.value("graph/time_unit", "min", type=str)
        self.time_unit.setCurrentIndex(self.time_unit.findData(dict(TIME_UNITS).get(saved_unit, 60)))
        self.time_unit.currentIndexChanged.connect(self._set_time_unit)
        time_label.setBuddy(self.time_unit)
        axes_fields.addRow(time_label, self.time_unit)
        window_label = bind_text(QLabel(), "Time window")
        window_controls = QHBoxLayout()
        self.time_window = QComboBox()
        bind_choices(self.time_window, (("From the beginning", "all"), ("Manual", "manual")))
        saved_window = self.settings.value("graph/time_window", "all", type=str)
        self.time_window.setCurrentIndex(max(0, self.time_window.findData(saved_window)))
        self.window_duration = TimingSpinBox()
        self.window_duration.setDecimals(3)
        self.window_duration.setRange(0.001, 999_999)
        self.window_duration.setLocale(decimal_locale(self.decimal_separator))
        self.window_duration.setValue(self.settings.value("graph/window_duration", 10.0, type=float))
        bind_text(self.window_duration, "Time window duration", "setAccessibleName")
        self.window_unit = QComboBox()
        bind_choices(self.window_unit, TIME_UNITS)
        saved_window_unit = self.settings.value("graph/window_unit", "min", type=str)
        self.window_unit.setCurrentIndex(self.window_unit.findData(dict(TIME_UNITS).get(saved_window_unit, 60)))
        bind_text(self.window_unit, "Time window unit", "setAccessibleName")
        for control in (self.time_window, self.window_duration, self.window_unit):
            window_controls.addWidget(control)
        window_label.setBuddy(self.time_window)
        axes_fields.addRow(window_label, window_controls)
        axes_fields.addRow(scale_label, self.scale_mode)

        appearance_fields.addRow(aspect_label, self.aspect_ratio)
        background_label = bind_text(QLabel(), "Background")
        self.background = QComboBox()
        bind_choices(self.background, (("Auto", "auto"), ("White", "white"), ("Black", "black")))
        saved_background = self.settings.value("graph/background", "auto", type=str)
        self.background.setCurrentIndex(max(0, self.background.findData(saved_background)))
        self.background.currentIndexChanged.connect(self._change_background)
        background_label.setBuddy(self.background)
        appearance_fields.addRow(background_label, self.background)
        language_label = bind_text(QLabel(), "Language")
        self.language = QComboBox()
        bind_choices(self.language, (("Auto", "auto"), ("English", "en"), ("Français", "fr")))
        saved_language = self.settings.value("graph/language", "auto", type=str)
        self.language.setCurrentIndex(max(0, self.language.findData(saved_language)))
        self.language.currentIndexChanged.connect(self._change_graph_language)
        language_label.setBuddy(self.language)
        appearance_fields.addRow(language_label, self.language)
        appearance_fields.addRow(self.show_alarms)
        space_graph_menu(menu, self.palette())
        self.exports = ExportButtons()
        save = bind_text(self.exports.save_image, "Save image")
        save.clicked.connect(self._save_image)
        python_export = bind_text(self.exports.export_code, "Export code")
        python_export.clicked.connect(self._export_python)
        tools.addWidget(self.exports)

        self.table = GraphTable(0, 10)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.itemChanged.connect(self._edit_reference_value)
        style_table(self.table)
        self.table.setItemDelegateForColumn(2, ChannelNameDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for column in (0, 1, 3, 4, 5, 6, 7, self.table.SCALE_Y_COLUMN, self.table.REFERENCE_Y_COLUMN):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        header.moveSection(header.visualIndex(self.table.SCALE_Y_COLUMN), 4)
        header.moveSection(header.visualIndex(self.table.REFERENCE_Y_COLUMN), 5)
        self._translate_table()
        self.table.setMaximumWidth(1200)
        table_panel = QWidget()
        self._table_panel = table_panel
        table_row = QHBoxLayout(table_panel)
        table_row.setContentsMargins(0, 0, 0, 0)
        table_row.addStretch()
        table_row.addWidget(self.table, stretch=1)
        table_row.addStretch()
        layout.addWidget(table_panel)
        self._resize_table_panel()

        def set_plot_expanded(expanded):
            table_panel.setVisible(not expanded)
            page.setStretch(0, 0 if expanded else 1)
            page.setStretch(2, 0 if expanded else 1)
            self._update_expand_button()

        self.expand_button.toggled.connect(set_plot_expanded)
        self._update_expand_button()

        # Hover effects are drawn outside the set of items that drive auto-ranging.
        self.alarm_strokes = GraphCurve(
            optimize_display=False, antialias=False, connect="pairs",
            pen=pg.mkPen(ALARM_RED, width=3), shadowPen=pg.mkPen(ALARM_BORDER, width=5),
        )
        self.alarm_strokes.setZValue(2)
        view.addItem(self.alarm_strokes, ignoreBounds=True)
        self.alarm_markers = pg.ScatterPlotItem(
            size=9, pen=pg.mkPen(ALARM_BORDER, width=2), brush=pg.mkBrush(ALARM_RED),
        )
        self.alarm_markers.setZValue(3)
        self.alarm_markers.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        view.addItem(self.alarm_markers, ignoreBounds=True)
        self.hover_overlay = GraphCurve(optimize_display=False, antialias=False)
        self.hover_overlay.setZValue(1)
        self.hover_overlay.hide()
        view.addItem(self.hover_overlay, ignoreBounds=True)
        # Draw the hover marker directly instead of using a cached scatter sprite.
        self.cursor_point = QGraphicsEllipseItem(-4.5, -4.5, 9, 9)
        self.cursor_point.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.cursor_point.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.cursor_point.setZValue(4)
        self.cursor_point.hide()
        view.addItem(self.cursor_point, ignoreBounds=True)

        self.series = []
        self._reference_checks = None
        self.highlighted_curve = None
        self.recent_colors = self.settings.value("graph/recent_colors", [], type=list)[:5]
        self.times = array("d")
        self.first_time = None
        self.latest_time = None
        self.first_positive_time = None
        self.max_channel_offset = 0.0
        self.live_time_window = None
        self.alarm_indices = []
        self.times_sorted = True
        self.live_y_range = None
        self.live_history = None
        self.display_key = None
        self.render_context = None
        self.render_revision = 0
        self.render_work = None
        self.render_pool = QThreadPool(self)
        self.render_pool.setMaxThreadCount(1)
        self.render_timer = QTimer(self, interval=100, singleShot=True)
        self.render_timer.timeout.connect(self._render_curves)
        view.sigXRangeChanged.connect(self._schedule_render)
        view.sigYRangeChanged.connect(self._schedule_render)
        view.geometryChanged.connect(self._schedule_render)
        plot.ctrl.averageGroup.toggled.connect(self._schedule_render)
        for control in (plot.ctrl.downsampleCheck, plot.ctrl.autoDownsampleCheck):
            control.toggled.connect(self._schedule_render)
        data_tab.scan_channels_changed.connect(self._set_channels)
        data_tab.samples_ready.connect(self._append_samples)
        data_tab.alarm_display_changed.connect(self._render_alarm_markers)
        data_tab.acquisition_active.connect(self._schedule_render)
        self.time_window.currentIndexChanged.connect(self._set_time_window)
        self.window_duration.valueChanged.connect(self._set_time_window)
        self.window_unit.currentIndexChanged.connect(self._set_time_window)
        self.point_tooltip = ChannelTooltip(self)
        tooltip_font = self.point_tooltip.font()
        tooltip_font.setPixelSize(GRAPH_TEXT_SIZE)
        self.point_tooltip.setFont(tooltip_font)
        self.plotWidget.viewport().installEventFilter(self)
        self.plotWidget.scene().sigMouseMoved.connect(self._show_tooltip)
        self.plotWidget.scene().contextMenu.clear()
        self._connect_plot_transforms(plot)
        self._update_time_window_fields()
        self._translate_plot_menus(plot)
        self._set_scale_mode()
        self._apply_palette()

    def _translate_table(self):
        """Update the column labels and per-channel scale tooltip."""
        headers = ("Instrument", "Channel number", "Channel name", "Scale",
                   "Show", "Color", "Marker", "Linestyle", "Scale Y", "Reference Y")
        self.table.setHorizontalHeaderLabels([tr(header) for header in headers])
        self._resize_table_controls()
        for row in range(self.table.rowCount()):
            self.table.item(row, 3).setToolTip(tr("Normalized value = measured value ÷ this factor"))

    def _resize_table_controls(self):
        """Fit translated headers and the controls shared by every graph row."""
        controls = {}
        if self.table.rowCount():
            controls = {column: self.table.cellWidget(0, column).sizeHint()
                        for column in range(4, 8)}
        header = self.table.horizontalHeader()
        for column, width in ((0, 140), (1, 125), (3, 65), (4, 55), (5, 60), (6, 110), (7, 125), (8, 96), (9, 112)):
            if column in controls:
                width = max(width, controls[column].width() + 1)
            header.resizeSection(column, max(width, header.sectionSizeHint(column)))
        rows = self.table.verticalHeader()
        rows.resetDefaultSectionSize()
        if controls:
            rows.setDefaultSectionSize(max(rows.defaultSectionSize(), max(size.height() for size in controls.values()) + 1))
        if hasattr(self, "_table_panel"):
            self._resize_table_panel()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_table_panel"):
            self._resize_table_panel()

    def _resize_table_panel(self):
        """Fit short tables and cap tall ones at the former 2:3 table-to-plot share."""
        table = self.table
        header_height = table.horizontalHeader().sizeHint().height()
        row_height = table.verticalHeader().defaultSectionSize()
        frame_height = header_height + 2 * table.frameWidth()
        minimum = frame_height + 2 * row_height
        wanted = max(minimum, frame_height + table.rowCount() * row_height)
        available = self.height() - 2 * self._graph_layout.spacing()
        for layout in (self._page_layout, self._graph_layout):
            margins = layout.contentsMargins()
            available -= margins.top() + margins.bottom()
        # Use the old two-row export height so the space saved there goes to the plot.
        old_options_height = 2 * self.exports.sizeHint().height() + 3
        cap = max(minimum, (available - old_options_height) * 2 // 5)
        self._table_panel.setFixedHeight(min(wanted, cap))

    def retranslate(self):
        """Refresh graph labels, menus and color controls after an interface language change."""
        self._update_expand_button()
        self._update_highlight_tooltip()
        self.exports.updateGeometry()
        self.exports.position_buttons()
        self._translate_table()
        for row, series in enumerate(self.series):
            button = self.table.cellWidget(row, 5).findChild(QToolButton)
            previous_menu = button.menu()
            self._install_color_menu(series, button)
            previous_menu.deleteLater()
        plot = self.plotWidget.getPlotItem()
        self._translate_plot_menus(plot)
        self._update_axis_labels()

    def _update_expand_button(self):
        """Show the icon and accessible action for the current plot layout."""
        expanded = self.expand_button.isChecked()
        symbol = "collapse" if expanded else "expand"
        self.expand_button.setIcon(action_icon(self.palette(), symbol, stroke=1.6))
        label = tr("Restore graph layout" if expanded else "Expand graph")
        self.expand_button.setToolTip(label)
        self.expand_button.setAccessibleName(label)

    def _sync_zoom_button(self, view):
        """Keep the toolbar and plot cursor in sync with the current mouse mode."""
        zooming = view.state["mouseMode"] == view.RectMode
        self.zoom_button.setChecked(zooming)
        cursor = Qt.CursorShape.CrossCursor if zooming else Qt.CursorShape.ArrowCursor
        self.plotWidget.viewport().setCursor(cursor)

    def _update_highlight_tooltip(self):
        label = ("Disable curve highlighting" if self.highlight_button.isChecked()
                 else "Enable curve highlighting")
        self.highlight_button.setToolTip(tr(label))

    def _set_hover_highlighting(self, enabled):
        self.settings.setValue("graph/highlight_curves", enabled)
        self._update_highlight_tooltip()
        if not enabled:
            self._highlight_curve(None)

    def _setup_plot_menu(self, plot):
        """Keep common graph actions and expose the useful plot submenus directly."""
        view = plot.getViewBox()
        menu = view.menu
        for action in menu.actions():
            if action is not menu.viewAll:
                menu.removeAction(action)
        menu.viewAll.triggered.disconnect(menu.autoRange)
        menu.viewAll.triggered.connect(self._reset_view)
        self.show_all_action = menu.addAction(tr("Show all curves"))
        self.show_all_action.triggered.connect(lambda: self._show_curves())
        view.context_actions = (menu.viewAll, self.show_all_action, menu.addSeparator())
        menu.aboutToHide.connect(self._hide_plot_context_actions)
        self._hide_plot_context_actions()

        transforms, downsample, average, alpha, grid, *_ = plot.ctrlMenu.actions()
        for action in (downsample, average, alpha):
            plot.ctrlMenu.removeAction(action)
        plot.ctrl.phasemapCheck.hide()
        self._plot_option_actions = (("Transforms", transforms), ("Grid", grid))
        for _, action in self._plot_option_actions:
            menu.addAction(action)

    def _hide_plot_context_actions(self):
        for action in self.plotWidget.getViewBox().context_actions:
            action.setVisible(False)

    def _translate_plot_menus(self, plot):
        """Translate the graph actions and the controls in their submenus."""
        menu = plot.getViewBox().menu
        menu.viewAll.setText(tr("Reset view"))
        self.show_all_action.setText(tr("Show all curves"))
        self.axes_menu.setTitle(tr("Axes"))
        self.appearance_menu.setTitle(tr("Appearance"))
        plot.ctrl.retranslateUi(plot.ctrlMenu)
        for source, action in self._plot_option_actions:
            action.setText(QCoreApplication.translate("PlotItem", source))
        space_graph_menu(menu, self.palette())

    def changeEvent(self, event):
        """Refresh graph colors when the Qt palette changes."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "series"):
            self._apply_palette()
            space_graph_menu(self.plotWidget.getViewBox().menu, self.palette())
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and hasattr(self, "expand_button"):
            self._update_expand_button()

    def _apply_palette(self):
        """Apply the selected background and contrast colors to the axes and legend."""
        mode = self.background.currentData()
        base = self.palette().base().color()
        background = base
        if mode == "black" and base.lightness() >= 128:
            background = QColor(DARK_BACKGROUND)
        elif mode == "white" and base.lightness() < 128:
            background = QColor(LIGHT_BACKGROUND)
        dark = background.lightness() < 128
        self.plotWidget.getViewBox().zoom_outline = QColor("#8cc5ff" if dark else "#2363ab")
        foreground = QColor("#e6e8ed" if dark else "#202328")
        self.plotWidget.setBackground(background)
        self.reference_line.setPen(pg.mkPen(foreground, width=1.5))
        self.cursor_point.setBrush(foreground)
        self.cursor_point.setPen(QPen(background))
        self.reset_button.setIcon(action_icon(self.palette(), "retry"))
        self.zoom_button.setIcon(action_icon(self.palette(), "zoom", stroke=1.6))
        self.highlight_button.setIcon(action_icon(self.palette(), "highlight", stroke=1.4))
        self.options_button.setIcon(action_icon(self.palette(), "gear", stroke=1.3))
        for side in ("left", "right", "top", "bottom"):
            axis = self.plotWidget.getAxis(side)
            axis.setPen(QColor("#9398a1" if dark else "#68717d"))
            axis.setTextPen(foreground)
        self.legend.set_text_color(foreground)
        self._style_highlighted_curve()

    def _change_background(self):
        """Save the background preference and update the plot palette."""
        self.settings.setValue("graph/background", self.background.currentData())
        self._apply_palette()

    def _save_grid_settings(self):
        """Persist the two grid directions and their shared opacity."""
        controls = self.plotWidget.getPlotItem().ctrl
        self.settings.setValue("graph/grid_x", controls.xGridCheck.isChecked())
        self.settings.setValue("graph/grid_y", controls.yGridCheck.isChecked())
        self.settings.setValue("graph/grid_opacity", controls.gridAlphaSlider.value())
        self._update_reference_grid()

    def _change_graph_language(self):
        """Save the graph language and refresh the axis formatting immediately."""
        self.settings.setValue("graph/language", self.language.currentData())
        self.update_graph_language()

    def _preferred_graph_language(self):
        """Resolve Auto to the interface language."""
        preferred = self.settings.value("graph/language", "auto", type=str)
        return preferred if preferred in ("fr", "en") else current_language()

    def update_graph_language(self):
        """Apply the selected graph language to labels, ticks and hover formatting."""
        self.graph_language = self._preferred_graph_language()
        self.decimal_separator = "," if self.graph_language == "fr" else "."
        self.window_duration.setLocale(decimal_locale(self.decimal_separator))
        for side in ("bottom", "left"):
            self.plotWidget.getAxis(side).set_decimal_separator(self.decimal_separator)
        self._update_axis_labels()
        for row, series in enumerate(self.series):
            self._update_reference_cells(row, series)
        self._refresh_legend()
        self.point_tooltip.hide()

    def _connect_plot_transforms(self, plot):
        controls = plot.ctrl
        self._coordinate_modes = {
            "fft": (controls.fftCheck, plot.updateSpectrumMode),
            "derivative": (controls.derivativeCheck, plot.updateDerivativeMode),
            "phase": (controls.phasemapCheck, plot.updatePhasemapMode),
        }
        for checkbox, update in self._coordinate_modes.values():
            checkbox.toggled.disconnect(update)
            checkbox.toggled.connect(
                lambda enabled, button=checkbox, apply=update: self._set_coordinate_mode(button, apply, enabled)
            )
        for checkbox in (controls.subtractMeanCheck, controls.logXCheck, controls.logYCheck):
            checkbox.toggled.connect(self._transform_changed)

    def _set_coordinate_mode(self, button, update, enabled):
        # These modes each replace the coordinate arrays and cannot be stacked.
        if enabled:
            for other, _ in self._coordinate_modes.values():
                if other is not button:
                    other.setChecked(False)
        update()
        self._transform_changed()

    def _coordinate_mode(self):
        return next((mode for mode, (button, _) in self._coordinate_modes.items() if button.isChecked()), "")

    def _log_axes(self):
        controls = self.plotWidget.getPlotItem().ctrl
        return controls.logXCheck.isChecked(), controls.logYCheck.isChecked()

    def _subtract_mean(self):
        return self.plotWidget.getPlotItem().ctrl.subtractMeanCheck.isChecked()

    def _transform_changed(self):
        self._update_time_window_fields()
        self._update_axis_labels()
        self._refresh_legend()
        self.cursor_point.hide()
        self.point_tooltip.hide()
        self._highlight_curve(None)
        self._render_curves()

    def _update_axis_labels(self):
        """Describe the displayed coordinates in the selected graph language."""
        mode = self._coordinate_mode()
        log_x, _ = self._log_axes()
        unit = self.time_unit.currentText()
        scaled = self.scale_mode.currentData() == "normalized"
        language = self.graph_language
        value = tr("Normalized value" if scaled else "Value", language=language)
        x_label = tr("Time ({unit})", language=language, unit=unit)
        y_label = value
        if mode == "fft":
            x_label = tr("Frequency ({unit})", language=language, unit="Hz" if unit == "s" else f"{unit}⁻¹")
            y_label = tr("Normalized FFT amplitude" if scaled else "FFT amplitude", language=language)
        elif mode in ("derivative", "phase"):
            label = "Normalized derivative dY/dt" if scaled else "Derivative dY/dt"
            y_label = tr(label, language=language)
            if mode == "phase":
                x_label = tr("Normalized Y value" if scaled else "Y value", language=language)
        elif self._subtract_mean():
            y_label = tr("{label} − mean", language=language, label=value)
        if self.scale_mode.currentData() == "reference":
            y_label = tr("Ref", language=language)
        for side, label in (("bottom", x_label), ("left", y_label)):
            self.plotWidget.setLabel(side, label, **{"font-size": AXIS_LABEL_SIZE})
            # Reposition the label even if the axis geometry did not change.
            self.plotWidget.getAxis(side).resizeEvent()
        self.plotWidget.setLimits(xMin=self._default_x_min if mode == "phase" or log_x else 0)

    def _set_scale_mode(self):
        """Switch Y-axis modes while preserving each curve's reference settings."""
        mode = self.scale_mode.currentData()
        self.settings.setValue(GRAPH_SCALE_MODE_KEY, mode)
        reference_mode = mode == "reference"
        self.table.setColumnHidden(3, mode != "normalized")
        for column in (self.table.SCALE_Y_COLUMN, self.table.REFERENCE_Y_COLUMN):
            self.table.setColumnHidden(column, not reference_mode)
        view = self.plotWidget.getViewBox()
        if view.reference_mode != reference_mode:
            view.reference_mode = reference_mode
            view.dragged_curve = None
            self._set_reference_axes(reference_mode)
        self.reference_line.setVisible(reference_mode)
        self._update_axis_labels()
        self.cursor_point.hide()
        self.point_tooltip.hide()
        self.live_y_range = None
        self._render_curves()
        self._refresh_legend()
        if not reference_mode:
            view.enableAutoRange(axis="y")

    def _set_reference_axes(self, enabled):
        plot = self.plotWidget.getPlotItem()
        view = plot.getViewBox()
        controls = plot.ctrl
        checks = (controls.fftCheck, controls.derivativeCheck, controls.phasemapCheck,
                  controls.subtractMeanCheck, controls.logYCheck)
        if enabled:
            self._reference_checks = tuple(checkbox.isChecked() for checkbox in checks)
        for checkbox, checked in zip(checks, self._reference_checks):
            with QSignalBlocker(checkbox):
                checkbox.setChecked(not enabled and checked)
            checkbox.setEnabled(not enabled)
        if not enabled:
            self._reference_checks = None
        for side in ("left", "right"):
            plot.getAxis(side).setLogMode(controls.logYCheck.isChecked())
        left_axis = plot.getAxis("left")
        left_axis.setStyle(showValues=not enabled)
        left_axis.setWidth(PLOT_BORDER_WIDTH if enabled else None)
        left_axis.setTicks([[(n, "") for n in range(-5, 6)]] if enabled else None)
        self._update_reference_grid()
        view.setMouseEnabled(y=not enabled)
        view.setLimits(yMin=-5 if enabled else None, yMax=5 if enabled else None,
                       minYRange=10 if enabled else None, maxYRange=10 if enabled else None)
        if enabled:
            view.setYRange(-5, 5, padding=0)

    def _update_reference_grid(self):
        plot = self.plotWidget.getPlotItem()
        opacity = plot.ctrl.gridAlphaSlider.value()
        configured_grid = opacity if plot.ctrl.yGridCheck.isChecked() else False
        if self.scale_mode.currentData() == "reference":
            plot.getAxis("left").setGrid(max(64, opacity))
            plot.getAxis("right").setGrid(False)
        else:
            plot.getAxis("left").setGrid(configured_grid)
            plot.getAxis("right").setGrid(configured_grid)

    def _set_aspect_ratio(self):
        """Persist the plot shape and apply it to the on-screen plot."""
        selected = self.aspect_ratio.currentData()
        self.settings.setValue("graph/aspect_ratio", selected)
        self.plot_area.set_ratio(ASPECT_RATIOS[selected])

    def _reset_view(self):
        self.live_y_range = None
        self.live_time_window = None
        view = self.plotWidget.getViewBox()
        if self.scale_mode.currentData() == "reference":
            for row, series in enumerate(self.series):
                self._fit_reference(row, series)
            self._refresh_legend()
            view.enableAutoRange(axis="x")
            view.setYRange(-5, 5, padding=0)
        else:
            view.enableAutoRange()
        self._render_curves()

    def _set_time_unit(self):
        """Persist the time unit and redraw samples in that unit."""
        self.settings.setValue("graph/time_unit", TIME_UNITS[self.time_unit.currentIndex()][0])
        self._update_axis_labels()
        self._refresh_legend()
        self.cursor_point.hide()
        self._render_curves()
        self.plotWidget.getViewBox().enableAutoRange(axis="x")

    def _update_time_window_fields(self):
        temporal = self._coordinate_mode() in ("", "derivative")
        self.time_window.setEnabled(temporal)
        manual = temporal and self.time_window.currentData() == "manual"
        self.window_duration.setEnabled(manual)
        self.window_unit.setEnabled(manual)

    def _set_time_window(self):
        self.settings.setValue("graph/time_window", self.time_window.currentData())
        self.settings.setValue("graph/window_duration", self.window_duration.value())
        self.settings.setValue("graph/window_unit", TIME_UNITS[self.window_unit.currentIndex()][0])
        self._update_time_window_fields()
        self.live_time_window = None
        self.live_history = None
        self.plotWidget.getViewBox().enableAutoRange(axis="x")
        self._render_curves()

    def _window_seconds(self):
        if self.time_window.currentData() == "manual" and self._coordinate_mode() in ("", "derivative"):
            return self.window_duration.value() * self.window_unit.currentData()
        return None

    def _time_axis_bounds(self, unit, duration, logarithmic):
        """Return elapsed-time bounds independently of sample order and Y scaling."""
        latest = self.latest_time
        origin = self.first_positive_time if logarithmic else self.first_time
        if origin is None or self._coordinate_mode() not in ("", "derivative"):
            return None
        # A first reading can arrive after the acquisition clock has started.
        # Keep linear time windows aligned to that clock's zero.
        origin = origin if logarithmic else 0
        live = self.data_tab.worker is not None
        if duration is not None:
            if live:
                step = duration / 2
                steps = max(0, floor((latest - origin - duration) / step) + 1)
                start = origin + steps * step
            else:
                start = max(origin, latest - duration)
            bounds = start, start + duration
        elif live:
            current = self.live_time_window
            if current is None or origin != current[0] or latest >= current[1]:
                span = max(latest - origin, 1)
                self.live_time_window = origin, origin + span * (1 + LIVE_TIME_PADDING)
            bounds = self.live_time_window
        else:
            self.live_time_window = None
            return None
        return tuple(log10(value / unit) if logarithmic else value / unit for value in bounds)

    def _export_source(self):
        """Find a measurement path for the instruments shown on the graph."""
        data_tab = self.data_tab
        for port in data_tab.graph_channel_slices:
            worker = data_tab.workers.get(port)
            if worker is not None:
                return worker.path
        sources = [data_tab.recordings[port] for port in data_tab.graph_channel_slices
                   if port in data_tab.recordings and data_tab.recordings[port].source is not None]
        if sources:
            return sources[0].source
        return data_tab.acquisition.source if data_tab.acquisition is not None else None

    def _export_directory(self, source, settings_key):
        if source is not None and source.parent.is_dir():
            return source.parent
        return dialog_directory(self.settings, settings_key)

    def _save_image(self):
        """Choose an output path and save the current plot as an image or vector file."""
        filters = {tr(label): extension for label, extension in IMAGE_FILTERS.items()}
        source = self._export_source()
        suggested_name = acquisition_export_filename(source, "img.png")
        filename, selected = choose_file(
            self, tr("Save graph"), self._export_directory(source, IMAGE_DIRECTORY),
            ";;".join(filters),
            save=True, confirm_overwrite=False, suggested_name=suggested_name,
        )
        if not filename:
            return
        path = Path(filename)
        selected_suffix = filters.get(selected, ".png")
        if path.name == suggested_name:
            path = path.with_suffix(selected_suffix)
        elif path.suffix.lower() not in (*IMAGE_FILTERS.values(), ".jpeg"):
            path = Path(filename + selected_suffix)
        if not confirm_file_replacement(self, path, title="Replace existing image?"):
            return
        try:
            self._export_image(path)
        except OSError as exc:
            MessageBox.warning(self, tr("Graph export failed"), str(exc))
        else:
            remember_dialog_directory(self.settings, IMAGE_DIRECTORY, path)

    def _export_python(self):
        """Export a standalone Python script for the saved acquisition and current plot."""
        data_tab = self.data_tab
        instruments = [instrument for instrument in data_tab.table_instruments
                       if instrument.port in data_tab.graph_channel_slices]
        options = self._python_plot_options()
        recordings = []
        columns = {}
        for instrument in instruments:
            recording = data_tab.recordings.get(instrument.port)
            channels = data_tab.graph_channel_slices[instrument.port]
            if not recording or not recording.samples:
                continue
            if acquisition_snapshot([instrument], recording).columns is None:
                continue
            offset = 2 + sum(len(item.columns) for item in recordings)
            columns.update((index + 2, offset + index - channels.start)
                           for index in range(channels.start, channels.stop))
            recordings.append(recording)
        if not recordings or any(not item.source or not item.source.is_file() or
                                 item.source_rows < len(item.samples) for item in recordings):
            legacy = data_tab.acquisition
            snapshot = acquisition_snapshot(instruments, legacy)
            if (legacy is None or not legacy.source or len(legacy.instruments) < 2 or data_tab.workers
                    or snapshot.columns is None or legacy.source_rows != len(snapshot.samples)
                    or [item.port for item in snapshot.instruments] != [item.port for item in instruments]
                    or any(item.source for item in recordings)):
                MessageBox.information(self, tr("Export code"),
                                        tr("Save the acquisition file before exporting the Python code."))
                return
            recordings = [legacy]
        else:
            options["CURVES"] = [dict(curve, column=columns[curve["column"]])
                                 for curve in options["CURVES"] if curve["column"] in columns]
        timeline_start = data_tab.timeline_start if len(data_tab.table_instruments) > 1 else None
        filename, _ = choose_file(
            self, tr("Export code"),
            self._export_directory(recordings[0].source, PYTHON_DIRECTORY),
            tr("Python files (*.py)"), save=True, confirm_overwrite=False,
            suggested_name=acquisition_export_filename(recordings[0].source, "code.py"),
        )
        if not filename:
            return
        path = Path(filename).absolute()
        if path.suffix.casefold() != ".py":
            path = Path(str(path) + ".py")
        if not confirm_file_replacement(self, path):
            return
        try:
            write_graph_script(path, recordings, options, timeline_start=timeline_start)
        except OSError as exc:
            MessageBox.warning(self, tr("Graph export failed"), str(exc))
        else:
            remember_dialog_directory(self.settings, PYTHON_DIRECTORY, path)

    def _python_plot_options(self):
        """Capture visible curve styles, scales, axis limits and graph preferences."""
        self._render_curves(synchronous=True)
        view = self.plotWidget.getViewBox()
        view.updateAutoRange()
        x_limits, y_limits = view.viewRange()
        log_x, log_y = self._log_axes()
        if log_x:
            x_limits = [10 ** limit for limit in x_limits]
        if log_y:
            y_limits = [10 ** limit for limit in y_limits]
        size = self.plotWidget.viewport().size()
        scale_mode = self.scale_mode.currentData()
        scaled = scale_mode == "normalized"
        curves = []
        for column, series in enumerate(self.series, start=2):
            if not series.curve.isVisible():
                continue
            opts = series.curve.opts
            pen = opts["pen"]
            curves.append({
                "column": column,
                "label": matplotlib_label(self._legend_label(series)),
                "color": pen.color().name(),
                "linestyle": MPL_LINE_STYLES[pen.style()],
                "marker": MPL_MARKERS[opts["symbol"]],
                "width": pen.widthF() * 0.75,
                "marker_size": opts["symbolSize"] * 0.75,
                "exponent": series.exponent if scaled else 0,
                "reference_scale": (series.reference_y, series.scale_y) if scale_mode == "reference" else None,
            })
        return {
            "CURVES": curves,
            "SECONDS_PER_UNIT": self.time_unit.currentData(),
            "WINDOW_SECONDS": self._window_seconds(),
            "DECIMAL_SEPARATOR": self.decimal_separator,
            "X_LABEL": self.plotWidget.getAxis("bottom").labelText,
            "Y_LABEL": self.plotWidget.getAxis("left").labelText,
            "X_LIMITS": tuple(map(float, x_limits)),
            "Y_LIMITS": tuple(map(float, y_limits)),
            "AUTO_RANGE": tuple(map(bool, view.state["autoRange"])),
            "SCALE_ENABLED": scaled,
            "REFERENCE_MODE": scale_mode == "reference",
            "COORDINATE_MODE": self._coordinate_mode(),
            "SUBTRACT_MEAN": self._subtract_mean(),
            "LOG_AXES": (log_x, log_y),
            "GRID_AXES": (self.plotWidget.getPlotItem().ctrl.xGridCheck.isChecked(),
                          scale_mode == "reference" or self.plotWidget.getPlotItem().ctrl.yGridCheck.isChecked()),
            "GRID_OPACITY": self.plotWidget.getPlotItem().ctrl.gridAlphaSlider.value() / 255,
            "LEGEND_COLUMNS": max(1, len(self.legend.column_widths)),
            "BACKGROUND": self.plotWidget.backgroundBrush().color().name(),
            "FOREGROUND": self.legend.text_color.name(),
            "PLOT_ASPECT_RATIO": self.plot_area.ratio,
            "FIGURE_SIZE": (size.width() / 96, size.height() / 96),
        }

    def _export_image(self, path):
        """Render to a temporary output and commit the image atomically."""
        self.render_timer.stop()
        self._render_curves(synchronous=True)
        try:
            self._render_curves(full=True)
            self._write_image(path)
        finally:
            self._render_curves(synchronous=True)

    def _write_image(self, path):
        self.cursor_point.hide()
        source, size, legend_x = self._image_geometry()
        destination = QSaveFile(str(path))
        if not destination.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(destination.errorString())
        suffix = path.suffix.lower()
        if suffix in (".pdf", ".svg"):
            if suffix == ".pdf":
                surface = QPdfWriter(destination)
                surface.setResolution(96)
                surface.setPageSize(QPageSize(QSizeF(size) * (72 / 96), QPageSize.Unit.Point))
                surface.setPageMargins(QMarginsF(), QPageLayout.Unit.Point)
            else:
                surface = QSvgGenerator()
                surface.setOutputDevice(destination)
                surface.setResolution(96)
                surface.setSize(size)
                surface.setViewBox(QRectF(0, 0, size.width(), size.height()))
            self._render_image(surface, size, 1, source, legend_x)
            del surface
        else:
            dpi = 100
            scale = dpi / 96
            pixels = QSize(round(size.width() * scale), round(size.height() * scale))
            image = QImage(pixels, QImage.Format.Format_RGB32)
            image.setDotsPerMeterX(round(96 / 0.0254))
            image.setDotsPerMeterY(round(96 / 0.0254))
            self._render_image(image, pixels, scale, source, legend_x)
            # Record print resolution after painting so Qt keeps text at the scene's DPI.
            image.setDotsPerMeterX(round(dpi / 0.0254))
            image.setDotsPerMeterY(round(dpi / 0.0254))
            if not image.save(destination, "PNG" if suffix == ".png" else "JPEG", quality=95):
                raise OSError(tr("Could not encode the graph image."))
        if not destination.commit():
            raise OSError(destination.errorString())

    def _image_geometry(self):
        """Compute the export bounds for the plot and its complete legend."""
        view = self.plotWidget
        view.getPlotItem().layout.activate()
        view.scene().prepareForPaint()
        source = view.mapToScene(view.viewport().rect()).boundingRect()
        origin = self.legend.mapToScene(QPointF(0, 0))
        legend_x = origin.x() - source.left()
        source.setBottom(origin.y())
        width = max(source.width(), legend_x + self.legend.content_width + 12)
        height = source.height() + self.legend.content_height + 12
        return source, QSize(ceil(width), ceil(height)), legend_x

    def _render_image(self, surface, size, scale, source, legend_x):
        """Draw the plot scene and full legend onto the export surface."""
        self._highlight_curve(None)
        view = self.plotWidget
        plot = view.getPlotItem()
        exporter = Exporter(plot)
        optimized_curves = [series.curve for series in self.series if series.curve.isVisible()]
        if plot.average_curve.isVisible():
            optimized_curves.append(plot.average_curve)
        with QPainter(surface) as painter:
            if not painter.isActive():
                raise OSError(tr("Could not render the graph."))
            painter.fillRect(QRectF(0, 0, size.width(), size.height()), view.backgroundBrush())
            exporter.setExportMode(True, {"antialias": False, "resolutionScale": scale})
            previous_opacity = self.legend.opacity()
            self.legend.setOpacity(0)
            try:
                for curve in optimized_curves:
                    curve.set_display_optimization(False)
                plot_rect = QRectF(0, 0, source.width() * scale, source.height() * scale)
                view.scene().render(painter, plot_rect, source)
            finally:
                self.legend.setOpacity(previous_opacity)
                exporter.setExportMode(False)
                for curve in optimized_curves:
                    curve.set_display_optimization(True)
            painter.scale(scale, scale)
            painter.translate(legend_x, source.height())
            self.legend.draw_entries(painter)

    @staticmethod
    def _set_cell(table, row, column, text):
        """Insert a centered read-only graph table item."""
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        table.setItem(row, column, item)

    def _set_channels(self, channels):
        """Replace the previous curves and create controls for each scanned channel."""
        self.point_tooltip.hide()
        self._highlight_curve(None)
        self.render_timer.stop()
        self.legend.set_entries([])
        for series in self.series:
            self.plotWidget.removeItem(series.curve)
        self.series.clear()
        # A worker may still be reading a fixed prefix of the previous acquisition.
        self.times = array("d")
        self.first_time = None
        self.latest_time = None
        self.first_positive_time = None
        self.max_channel_offset = 0.0
        self.live_time_window = None
        self.alarm_indices = [[] for _ in channels]
        self.alarm_markers.clear()
        self.alarm_strokes.clear()
        self.times_sorted = True
        self.live_y_range = None
        self.live_history = None
        self.display_key = None
        self.render_context = None
        self.render_revision += 1
        self.cursor_point.hide()
        view = self.plotWidget.getViewBox()
        view.sample_bounds = None
        view.time_window_bounds = None
        view.enableAutoRange()
        self.table.clearSpans()
        self.table.setRowCount(0)

        first_row = 0
        mode = self._coordinate_mode()
        for row, (port, instrument, number, name, unit) in enumerate(channels):
            self.table.insertRow(row)
            if row and port != channels[first_row][0]:
                if row - first_row > 1:
                    self.table.setSpan(first_row, 0, row - first_row, 1)
                first_row = row
            self._set_cell(self.table, row, 0, instrument if row == first_row else "")
            self._set_cell(self.table, row, 1, str(number))
            self._set_cell(self.table, row, 2, name)
            self._set_cell(self.table, row, 3, "×1")
            self.table.item(row, 3).setToolTip(tr("Normalized value = measured value ÷ this factor"))

            color = (QColor(DEFAULT_COLORS[row][1]) if row < len(DEFAULT_COLORS)
                     else QColor.fromHsvF((row * 0.61803398875) % 1, 0.64, 0.93))
            curve = GraphCurve(
                pen=pg.mkPen(color, width=CURVE_WIDTH), antialias=False, symbolBrush=color,
                symbolPen=pg.mkPen(color), symbolSize=MARKER_SIZE, symbol=MARKERS[0][1],
            )
            self.plotWidget.addItem(curve)
            curve.setDerivativeMode(mode == "derivative")
            curve.setPhasemapMode(mode == "phase")
            series = GraphSeries(instrument, number, name, unit, curve)
            if len(self.data_tab.table_instruments) > 1:
                series.sampled_indices = array("q")
                series.sampled_values = array("d")
            self.series.append(series)
            with QSignalBlocker(self.table):
                for column in (self.table.SCALE_Y_COLUMN, self.table.REFERENCE_Y_COLUMN):
                    self._set_cell(self.table, row, column, "")
                    item = self.table.item(row, column)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            self._update_reference_cells(row, series)
            self._add_controls(row, series, color)

        if len(channels) - first_row > 1:
            self.table.setSpan(first_row, 0, len(channels) - first_row, 1)
        self._resize_table_controls()
        self._refresh_legend()
        self.plotWidget.getPlotItem().recomputeAverages()

    def _update_reference_cells(self, row, series):
        with QSignalBlocker(self.table):
            for column, value, tooltip in (
                (self.table.SCALE_Y_COLUMN, series.scale_y, "Positive measurement units per division"),
                (self.table.REFERENCE_Y_COLUMN, series.reference_y, "Measurement at the center line"),
            ):
                item = self.table.item(row, column)
                item.setText(display_decimal(f"{value:.4g}", self.decimal_separator))
                item.setToolTip(tr(tooltip))

    def _edit_reference_value(self, item):
        column = item.column()
        if column not in (self.table.SCALE_Y_COLUMN, self.table.REFERENCE_Y_COLUMN) or item.row() >= len(self.series):
            return
        series = self.series[item.row()]
        try:
            value = float(item.text().strip().replace(",", "."))
        except ValueError:
            value = float("nan")
        if isfinite(value):
            if column == self.table.REFERENCE_Y_COLUMN:
                series.reference_y = value
                series.reference_fitted = True
            elif value > 0:
                series.scale_y = value
                series.reference_fitted = True
        self._update_reference_cells(item.row(), series)
        self._reference_changed()

    def _move_reference_curve(self, curve, divisions, starting, finished):
        if starting:
            self.render_timer.stop()
            self.render_context = None
            self.display_key = None
            self.cursor_point.hide()
            self.point_tooltip.hide()
            self._highlight_curve(None)
            self.alarm_strokes.hide()
            self.alarm_markers.hide()
            self.plotWidget.getPlotItem().average_curve.hide()
        for row, series in enumerate(self.series):
            if series.curve is curve:
                reference = series.reference_y - divisions * series.scale_y
                if isfinite(reference):
                    # Translate the existing graphics, including the live tail.
                    offset = (series.reference_y - reference) / series.scale_y
                    curve.setY(curve.y() + offset)
                    series.reference_y = reference
                    series.reference_fitted = True
                if finished:
                    self._update_reference_cells(row, series)
                    self._reference_changed()
                break

    def _reference_changed(self):
        self.cursor_point.hide()
        self.point_tooltip.hide()
        self._refresh_legend()
        self._render_curves()

    def _fit_reference(self, row, series):
        if series.minimum > series.maximum:
            return
        low, high = float(series.minimum), float(series.maximum)
        reference = low / 2 + high / 2
        # Leave half a division of headroom at each end of the range.
        spread = max(abs(high - reference), abs(reference - low))
        scale = max(spread / 4.5, ulp(reference)) if spread else abs(reference) / 10 or 1.0
        series.reference_y, series.scale_y = reference, scale
        series.reference_fitted = True
        self._update_reference_cells(row, series)

    def _add_controls(self, row, series, color):
        """Add the visibility, color, marker and line style controls for a curve."""
        show = QCheckBox()
        bind_text(show, "Show {label}", "setAccessibleName", label=series.label)
        show.setChecked(True)
        show.toggled.connect(lambda visible: self._set_curve_visibility(series, visible))
        column = self.table.VISIBILITY_COLUMN
        self._set_cell(self.table, row, column, "")
        self._center_control(row, column, show)

        color_button = QToolButton()
        bind_text(color_button, "Color for {label}", "setAccessibleName", label=series.label)
        bind_text(color_button, "Choose curve color", "setToolTip")
        self._install_color_menu(series, color_button)
        color_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._set_curve_color(series, color_button, color)
        self._center_control(row, 5, color_button)

        marker = QComboBox()
        bind_text(marker, "Marker for {label}", "setAccessibleName", label=series.label)
        bind_choices(marker, MARKERS)
        marker.currentIndexChanged.connect(lambda _: self._set_curve_marker(series, marker.currentData()))
        self._set_cell(self.table, row, self.table.MARKER_COLUMN, "")
        self._center_control(row, self.table.MARKER_COLUMN, marker)
        self.table.connect_style_combo(marker, row, self.table.MARKER_COLUMN)

        style = QComboBox()
        bind_text(style, "Linestyle for {label}", "setAccessibleName", label=series.label)
        bind_choices(style, LINE_STYLES)
        style.currentIndexChanged.connect(lambda _: self._set_line_style(series, style.currentData()))
        self._set_cell(self.table, row, self.table.LINE_STYLE_COLUMN, "")
        self._center_control(row, self.table.LINE_STYLE_COLUMN, style)
        self.table.connect_style_combo(style, row, self.table.LINE_STYLE_COLUMN)

    def _install_color_menu(self, series, color_button):
        """Connect a palette menu to its curve and the shared recent colors."""
        menu = CurveColorMenu(COLORS, color_button)
        color_button.setMenu(menu)
        menu.aboutToShow.connect(
            lambda: menu.prepare(series.curve.opts["pen"].color(), self.recent_colors)
        )
        menu.selected.connect(lambda selected: self._choose_curve_color(series, color_button, selected))

    def _center_control(self, row, column, control):
        """Center an interactive widget in a graph table cell."""
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.addWidget(control, alignment=Qt.AlignmentFlag.AlignCenter)
        self.table.setCellWidget(row, column, container)

    def _choose_curve_color(self, series, button, color):
        """Apply the selected color and update the recent color preferences."""
        self._set_curve_color(series, button, color)
        code = color.name()
        self.recent_colors = [code, *(previous for previous in self.recent_colors if previous != code)][:5]
        self.settings.setValue("graph/recent_colors", self.recent_colors)

    def _set_curve_color(self, series, button, color):
        """Update the curve pen, the marker colors and the color swatch."""
        button.setIcon(color_swatch(color))
        pen = QPen(series.curve.opts["pen"])
        pen.setColor(color)
        series.curve.setPen(pen)
        series.curve.setSymbolBrush(color)
        series.curve.setSymbolPen(pg.mkPen(color))
        if series.tail is not None:
            series.tail.setPen(pen)
            series.tail.setSymbolBrush(color)
            series.tail.setSymbolPen(pg.mkPen(color))
        self.plotWidget.viewport().update()

    def _set_curve_marker(self, series, symbol):
        """Apply the chosen marker to the curve."""
        series.curve.setSymbol(symbol)
        if series.tail is not None:
            series.tail.setSymbol(symbol)
        self.plotWidget.viewport().update()

    def _set_line_style(self, series, style):
        """Apply the chosen line style while keeping the pen color and width."""
        pen = QPen(series.curve.opts["pen"])
        pen.setStyle(style)
        series.curve.setPen(pen)
        if series.tail is not None:
            series.tail.setPen(pen)
        self.plotWidget.viewport().update()

    def _set_curve_visibility(self, series, visible):
        """Update curve visibility and refresh the legend."""
        series.curve.setVisible(visible)
        self.cursor_point.hide()
        self.point_tooltip.hide()
        self._refresh_legend()
        self.live_y_range = None
        self._render_curves()

    def _show_curves(self, only=None):
        """Show all curves or isolate one, keeping the table checkboxes in sync."""
        for row, series in enumerate(self.series):
            visible = only is None or series.curve is only
            checkbox = self.table.cellWidget(row, self.table.VISIBILITY_COLUMN).findChild(QCheckBox)
            with QSignalBlocker(checkbox):
                checkbox.setChecked(visible)
            series.curve.setVisible(visible)
        self.cursor_point.hide()
        self.point_tooltip.hide()
        self._refresh_legend()
        self.live_y_range = None
        self._render_curves()

    def _show_curve_menu(self, curve, position):
        """Offer visibility actions for a curve or its legend entry."""
        self.cursor_point.hide()
        self.point_tooltip.hide()
        menu = QMenu(self)
        menu.addAction(tr("Isolate curve"), lambda: self._show_curves(curve))
        menu.addAction(tr("Show all curves"), lambda: self._show_curves())
        space_graph_menu(menu, self.palette())
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(position)

    def _refresh_legend(self):
        """Rebuild legend entries from the currently visible curves."""
        if self.highlighted_curve is not None and not self.highlighted_curve.isVisible():
            self._highlight_curve(None)
        visible = [series for series in self.series if series.curve.isVisible()]
        self.legend.set_entries((series.curve, self._legend_label(series)) for series in visible)
        limit = max(MIN_SAMPLES_PER_CURVE, GRAPH_SAMPLE_BUDGET // max(1, len(visible)))
        for series in visible:
            series.curve.set_screen_sample_limit(limit)
        self.plotWidget.getPlotItem().average_curve.set_screen_sample_limit(limit)
        interval = 200 if len(visible) > 30 else 100
        if self.render_timer.interval() != interval:
            self.render_timer.setInterval(interval)

    def _legend_label(self, series):
        """Combine the channel label with its scale factor and unit when applicable."""
        mode = self.scale_mode.currentData()
        unit = series.unit.strip()
        if mode == "reference":
            reference = display_decimal(f"{series.reference_y:.4g}", self.decimal_separator)
            scale = display_decimal(f"{series.scale_y:.4g}", self.decimal_separator)
            ref_label = tr("Ref", language=self.graph_language)
            per_division = f"{unit}/div" if unit else "/div"
            return f"{series.label} ({ref_label} {reference} · {scale} {per_division})"
        details = [series.factor] if mode == "normalized" else []
        if self._coordinate_mode() in ("derivative", "phase"):
            inverse_time = f"{self.time_unit.currentText()}⁻¹"
            unit = f"{unit}·{inverse_time}" if unit else inverse_time
        if unit:
            details.append(unit)
        return f"{series.label} ({', '.join(details)})" if details else series.label

    def _display_y(self, series, values):
        mode = self.scale_mode.currentData()
        if mode == "reference":
            return reference_samples(values, series.reference_y, series.scale_y)
        if mode == "normalized":
            return normalize_samples(values, series.exponent)
        return values

    def _schedule_render(self):
        if (self.isVisible() and self.times and not self.render_timer.isActive()
                and self.plotWidget.getViewBox().dragged_curve is None):
            self.render_timer.start()

    def _append_samples(self, samples, values, codes):
        """Store complete batches and refresh the visible plot at its own cadence."""
        if not self.series or values.shape[1] != len(self.series):
            return
        first = len(self.times)
        elapsed = [sample.minutes * 60 for sample in samples]
        batch_start, batch_end = min(elapsed), max(elapsed)
        offsets = None
        if any(sample.channel_offsets is not None for sample in samples):
            offsets = np.asarray([
                [sample.channel_offsets[index] for index in self.data_tab.graph_channel_indices]
                if sample.channel_offsets is not None else [0.0] * len(self.series)
                for sample in samples
            ])
            sample_times = np.asarray(elapsed)[:, None] + offsets
            sampled_times = sample_times[values != np.inf]
            if sampled_times.size:
                batch_end = max(batch_end, float(sampled_times.max()))
            self.max_channel_offset = max(self.max_channel_offset, float(offsets.max()))
        self.first_time = batch_start if self.first_time is None else min(self.first_time, batch_start)
        self.latest_time = batch_end if self.latest_time is None else max(self.latest_time, batch_end)
        positive = min((value for value in elapsed if value > 0), default=float("inf"))
        if offsets is not None:
            positive = min(positive, float(np.min(sampled_times[sampled_times > 0], initial=np.inf)))
        if isfinite(positive):
            self.first_positive_time = min(self.first_positive_time or positive, positive)
        if self.times_sorted:
            previous = self.times[-1] if self.times else elapsed[0]
            self.times_sorted = previous <= elapsed[0] and all(
                left <= right for left, right in zip(elapsed, elapsed[1:])
            )
        self.times.extend(elapsed)
        if codes is not None:
            rows, channels = np.nonzero(codes)
            for row, channel in zip(rows.tolist(), channels.tolist()):
                self.alarm_indices[channel].append(first + row)
        finite_values = np.where(np.isfinite(values), values, np.nan)
        minima = np.fmin.reduce(finite_values, axis=0, initial=np.inf)
        maxima = np.fmax.reduce(finite_values, axis=0, initial=-np.inf)
        resumed = np.fromiter((row for row, sample in enumerate(samples) if sample.after_pause), dtype=np.int64)
        for index, (series, raw, column, low, high) in enumerate(
            zip(self.series, values.T, finite_values.T, minima, maxima)
        ):
            series.values.frombytes(column.tobytes())
            if offsets is not None and series.channel_offsets is None:
                series.channel_offsets = array("d", [0.0]) * first
            if series.channel_offsets is not None:
                if offsets is None:
                    series.channel_offsets.extend(array("d", [0.0]) * len(elapsed))
                else:
                    series.channel_offsets.frombytes(offsets[:, index].tobytes())
            if series.sampled_indices is not None:
                sampled = np.flatnonzero(raw != np.inf)
                if resumed.size:
                    positions = np.searchsorted(sampled, resumed[raw[resumed] != np.inf])
                    series.resumed_indices.frombytes((positions + len(series.sampled_indices)).astype(np.int64).tobytes())
                series.sampled_indices.frombytes((sampled + first).astype(np.int64).tobytes())
                series.sampled_values.frombytes(column[sampled].tobytes())
            elif resumed.size:
                series.resumed_indices.frombytes((resumed + first).tobytes())
            series.minimum = min(series.minimum, low)
            series.maximum = max(series.maximum, high)
            if series.minimum <= series.maximum:
                series.peak = max(abs(series.minimum), abs(series.maximum))
        self._schedule_render()

    def _visible_time_indices(self):
        view = self.plotWidget.getViewBox()
        if (not self.times_sorted or self._coordinate_mode() or self._log_axes()[0]
                or (view.autoRangeEnabled()[0] and self._window_seconds() is None)):
            return 0, len(self.times)
        low, high = view.viewRange()[0]
        unit = self.time_unit.currentData()
        return (max(0, bisect_left(self.times, low * unit - self.max_channel_offset) - 1),
                min(len(self.times), bisect_right(self.times, high * unit) + 1))

    def _update_sample_bounds(self, visible, unit, scaled):
        """Keep the live Y range stable until a reading exceeds its bounds."""
        view = self.plotWidget.getViewBox()
        if not visible or self.latest_time is None:
            view.sample_bounds = (None, None)
            view.updateAutoRange()
            return
        live = self.data_tab.worker is not None
        y_bounds = None
        if not view.reference_mode:
            extrema = [normalize_samples(np.array([series.minimum, series.maximum]), series.exponent)
                       if scaled else (series.minimum, series.maximum)
                       for series in visible if series.minimum <= series.maximum]
            if extrema:
                low, high = min(low for low, _ in extrema), max(high for _, high in extrema)
                previous = self.live_y_range if live else None
                if previous is not None and previous[0] <= low <= high < previous[1]:
                    y_bounds = previous
                else:
                    if previous is not None:
                        low, high = min(low, previous[0]), max(high, previous[1])
                    span = high - low
                    padding = span * (0.25 if live else 0.02) if span else max(abs(high) * 0.05, 0.001)
                    y_bounds = low - padding, high + padding
        self.live_y_range = y_bounds if live else None
        x_bounds = None
        if view.time_window_bounds is None:
            span = max(self.latest_time, 1)
            x_bounds = 0, span * 1.02 / unit
        view.sample_bounds = x_bounds, y_bounds
        view.updateAutoRange()

    def _render_curves(self, *, full=False, synchronous=False):
        """Prepare bounded display data, retaining exact data for transforms and exports."""
        view = self.plotWidget.getViewBox()
        if view.dragged_curve is not None and not (full or synchronous):
            return
        plot = self.plotWidget.getPlotItem()
        scale_mode = self.scale_mode.currentData()
        scaled = scale_mode == "normalized"
        reference_mode = scale_mode == "reference"
        if reference_mode and view.autoRangeEnabled()[1]:
            view.setYRange(-5, 5, padding=0)
        unit = self.time_unit.currentData()
        duration = self._window_seconds()
        visible = []
        scale_changed = False
        for row, series in enumerate(self.series):
            exponent = floor(log10(series.peak)) if series.peak else 0
            if exponent != series.exponent:
                series.exponent = exponent
                self.table.item(row, 3).setText(series.factor)
                scale_changed = True
            if reference_mode and not series.reference_fitted and series.minimum <= series.maximum:
                self._fit_reference(row, series)
                scale_changed = True
            if series.curve.isVisible():
                visible.append(series)

        if scale_changed:
            self._refresh_legend()
        transform = self._coordinate_mode(), self._subtract_mean(), self._log_axes()
        time_plot = not (transform[0] or transform[1] or any(transform[2]))
        averaging = plot.ctrl.averageGroup.isChecked()
        custom_downsampling = plot.ctrl.downsampleCheck.isChecked()
        auto_detail = not (full or custom_downsampling)
        use_overview = auto_detail and not averaging and time_plot and self.times_sorted
        previous_bounds = view.time_window_bounds
        bounds = self._time_axis_bounds(unit, duration, transform[2][0])
        view.time_window_bounds = bounds
        bounds_changed = previous_bounds != bounds
        needs_follow = bounds is not None and view.autoRangeEnabled()[0] and tuple(view.targetRange()[0]) != bounds
        restore_auto_range = bounds_changed
        if duration is None and time_plot and not full and not averaging:
            if scale_changed and scaled:
                self.live_y_range = None
            self._update_sample_bounds(visible, unit, scaled)
        elif not full or duration is not None:
            self.live_y_range = None
            restore_auto_range = restore_auto_range or view.sample_bounds is not None
            view.sample_bounds = None
            if bounds_changed or needs_follow:
                view.updateAutoRange()

        start, stop = self._visible_time_indices() if use_overview else (0, len(self.times))
        budget = max(64, min(int(view.width()) * 2, GRAPH_SAMPLE_BUDGET // max(1, len(visible))))
        live_tail = (use_overview and self.data_tab.worker is not None and view.autoRangeEnabled()[0]
                     and stop > start and len(self.data_tab.table_instruments) == 1)
        history_stop = stop
        if live_tail:
            now = monotonic()
            if self.live_history is None or now >= self.live_history[1]:
                # Leave the latest batch in the part of the curve updated between overviews.
                self.live_history = max(start, stop - 1), now + 1
            history_stop = max(start, self.live_history[0])
        elif not full:
            self.live_history = None
        screen_window = None
        if auto_detail and not use_overview:
            ranges = tuple(None if automatic else tuple(limits)
                           for automatic, limits in zip(view.autoRangeEnabled(), view.viewRange()))
            if duration is not None and view.time_window_bounds is not None and view.autoRangeEnabled()[0]:
                ranges = view.time_window_bounds, ranges[1]
            screen_window = (budget, *ranges)
        average_window = screen_window if averaging else None
        synchronous = synchronous or full
        if synchronous:
            self.render_revision += 1
        context = (
            self.render_revision, full, use_overview, live_tail, duration,
            None if view.autoRangeEnabled()[0] else tuple(view.viewRange()[0]),
            budget if use_overview else None, screen_window, scale_mode, unit, transform,
            averaging, custom_downsampling,
            tuple((id(series), series.exponent if scaled else 0,
                   (series.reference_y, series.scale_y) if reference_mode else None) for series in visible),
        )
        self.render_context = context
        key = context, start, stop, history_stop
        if key == self.display_key or (not synchronous and self.render_work is not None):
            return

        windows = []
        plans = []
        for series in visible:
            exponent = series.exponent if scaled else 0
            reference_scale = (series.reference_y, series.scale_y) if reference_mode else None
            overview = SampleOverview() if synchronous and self.render_work is not None else series.overview
            values = series.sampled_values if series.sampled_indices is not None else series.values
            history_budget = budget if use_overview else None
            history_key = (start, history_stop, history_budget, screen_window, unit, exponent, transform,
                           reference_scale)
            new_history = average_window is not None or history_key != series.history_key
            if new_history:
                curve_window = None if average_window is not None else screen_window
                windows.append(CurveSamples(self.times, values, series.sampled_indices, overview, start,
                                            history_stop, unit, exponent, history_budget, transform, curve_window,
                                            resumed_indices=series.resumed_indices, reference_scale=reference_scale,
                                            channel_offsets=series.channel_offsets))
            if live_tail:
                tail_start = max(start, history_stop - 1)
                windows.append(CurveSamples(self.times, values, series.sampled_indices, overview,
                                            tail_start, stop, unit, exponent, max(64, budget // 4),
                                            resumed_indices=series.resumed_indices, reference_scale=reference_scale,
                                            channel_offsets=series.channel_offsets))
            plans.append((series, history_key, new_history, live_tail))

        work = (key, plans, restore_auto_range, full, auto_detail, average_window is not None)
        if synchronous or not windows:
            self._apply_plot_samples(*work, prepare_plot_samples(windows, average_window))
        else:
            self.render_work = work
            job = PreparePlot(windows, average_window)
            job.signals.finished.connect(self._plot_prepared, Qt.ConnectionType.QueuedConnection)
            self.render_pool.start(job)

    @Slot(object)
    def _plot_prepared(self, result):
        work = self.render_work
        key = work[0]
        self.render_work = None
        if result is not None and key[0] == self.render_context and self.isVisible():
            self._apply_plot_samples(*work, result)
        if result is not None:
            self._schedule_render()

    def _apply_plot_samples(self, key, plans, restore_auto_range, full, screen_prepared,
                            prepared_average, result):
        """Apply prepared coordinates and paint them on the GUI thread."""
        self.display_key = key
        plot = self.plotWidget.getPlotItem()
        plot.prepared_average = prepared_average
        coordinates, average = result
        coordinates = iter(coordinates)
        for series, history_key, new_history, live_tail in plans:
            if new_history:
                series.curve.set_prepared_data(*next(coordinates), screen_prepared=screen_prepared)
                series.history_key = history_key
            # Keep the drag preview in place until its replacement data arrives.
            if series.curve.y():
                series.curve.setY(0)
            if live_tail:
                if series.tail is None:
                    options = series.curve.opts
                    series.tail = GraphCurve(optimize_display=False, antialias=False, pen=options["pen"],
                                             symbol=options["symbol"], symbolSize=options["symbolSize"],
                                             symbolBrush=options["symbolBrush"], symbolPen=options["symbolPen"])
                    series.tail.setParentItem(series.curve)
                series.tail.setData(*next(coordinates))
                series.tail.show()
            elif series.tail is not None:
                series.tail.hide()
        if prepared_average:
            plot.show_average(average)
        else:
            plot.recomputeAverages()
        if restore_auto_range:
            self.plotWidget.getViewBox().updateAutoRange()
        self._render_alarm_markers(full=full)
        if self.highlighted_curve is not None:
            self._style_highlighted_curve()

    def _set_show_alarms(self, enabled):
        self.settings.setValue("graph/show_alarms", enabled)
        self._render_alarm_markers()

    def _render_alarm_markers(self, *, full=False):
        if (not self.show_alarms.isChecked() or not self.data_tab.alarms_enabled
                or self._coordinate_mode() or self._subtract_mean()
                or self.plotWidget.getViewBox().dragged_curve is not None):
            self.alarm_strokes.hide()
            self.alarm_markers.hide()
            return
        first, stop = (0, len(self.times)) if full else self._visible_time_indices()
        last = len(self.times) - 1
        visible_count = sum(series.curve.isVisible() for series in self.series)
        budget = max(64, GRAPH_SAMPLE_BUDGET // max(1, 4 * visible_count))
        log_x, log_y = self._log_axes()
        seconds_per_unit = self.time_unit.currentData()
        point_x, point_y, stroke_x, stroke_y = [], [], [], []

        for row, (series, indices) in enumerate(zip(self.series, self.alarm_indices)):
            if not series.curve.isVisible():
                continue
            start_index = bisect_left(indices, first)
            stop_index = bisect_left(indices, stop, lo=start_index)
            if not full and stop_index - start_index > budget:
                positions = np.linspace(start_index, stop_index - 1, num=budget, dtype=int)
                displayed = np.fromiter((indices[position] for position in positions), dtype=int)
            else:
                displayed = np.asarray(indices[start_index:stop_index], dtype=int)
            if not displayed.size:
                continue

            def coordinates(sample_indices):
                elapsed = np.fromiter((self.times[index] for index in sample_indices), dtype=float)
                if series.channel_offsets is not None:
                    elapsed += np.fromiter((series.channel_offsets[index] for index in sample_indices), dtype=float)
                y = np.asarray([series.values[index] for index in sample_indices])
                y = self._display_y(series, y)
                return self._alarm_axis(elapsed / seconds_per_unit, log_x), self._alarm_axis(y, log_y)

            x, y = coordinates(displayed)
            valid = np.isfinite(x) & np.isfinite(y)
            point_x.extend(x[valid])
            point_y.extend(y[valid])
            alarm_channel = self.data_tab.alarm_channels.get(self.data_tab.graph_channel_indices[row])
            if alarm_channel is None or series.curve.opts["pen"].style() == Qt.PenStyle.NoPen:
                continue

            # Only segments incident on an out-of-range sample can cross a limit.
            if series.sampled_indices is None:
                starts = np.union1d(displayed[displayed < last], displayed[displayed > first] - 1)
                ends = starts + 1
            else:
                sampled = np.asarray(series.sampled_indices)
                positions = np.searchsorted(sampled, displayed)
                pairs = np.union1d(positions[positions < len(sampled) - 1], positions[positions > 0] - 1)
                starts, ends = sampled[pairs], sampled[pairs + 1]
            x0, y0 = coordinates(starts)
            x1, y1 = coordinates(ends)
            valid = np.isfinite(x0) & np.isfinite(x1) & np.isfinite(y0) & np.isfinite(y1)
            x0, y0, x1, y1 = x0[valid], y0[valid], x1[valid], y1[valid]
            _, _, minimum, maximum = alarm_channel
            for limit, lower in ((minimum, True), (maximum, False)):
                if limit is None:
                    continue
                threshold = self._display_y(series, limit)
                if log_y and threshold <= 0:
                    if lower:
                        continue
                    outside_start = outside_end = np.ones(y0.shape, dtype=bool)
                else:
                    threshold = self._alarm_axis(threshold, log_y)
                    outside_start = y0 < threshold if lower else y0 > threshold
                    outside_end = y1 < threshold if lower else y1 > threshold
                outside = outside_start | outside_end
                crossing = outside_start ^ outside_end
                split_x = x0.copy()
                split_x[crossing] += ((x1[crossing] - x0[crossing])
                                      * ((threshold - y0[crossing]) / (y1[crossing] - y0[crossing])))
                stroke_x.extend(np.column_stack((np.where(outside_start, x0, split_x),
                                                  np.where(outside_end, x1, split_x)))[outside].ravel())
                stroke_y.extend(np.column_stack((np.where(outside_start, y0, threshold),
                                                  np.where(outside_end, y1, threshold)))[outside].ravel())

        self.alarm_strokes.setData(x=np.asarray(stroke_x), y=np.asarray(stroke_y))
        self.alarm_markers.setData(np.asarray(point_x), np.asarray(point_y))
        self.alarm_strokes.show()
        self.alarm_markers.show()

    @staticmethod
    def _alarm_axis(values, logarithmic):
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.log10(values) if logarithmic else values

    def eventFilter(self, watched, event):
        """Clear the point tooltip and marker when the pointer leaves the plot viewport."""
        if event.type() == QEvent.Type.Leave and watched is self.plotWidget.viewport():
            self.point_tooltip.hide()
            self.cursor_point.hide()
            self._highlight_curve(None)
        return super().eventFilter(watched, event)

    def _use_raster_viewport(self):
        """Recover if the OpenGL widget cannot initialize in the graph window."""
        logging.getLogger(__name__).warning(
            "Could not initialize the graph's OpenGL viewport. Using the CPU renderer."
        )
        viewport = QWidget()
        self.plotWidget.setViewport(viewport)
        self.plotWidget.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        viewport.installEventFilter(self)

    def showEvent(self, event):
        """Catch up with measurements received while the graph was hidden."""
        super().showEvent(event)
        if self.times:
            self.render_timer.start()

    def hideEvent(self, event):
        """Dismiss the point tooltip when hiding the graph tab."""
        self.point_tooltip.hide()
        self.cursor_point.hide()
        self._highlight_curve(None)
        self.render_timer.stop()
        super().hideEvent(event)

    def _curve_at(self, position):
        """Hit-test line strokes and markers in scene coordinates."""
        view = self.plotWidget.getViewBox()
        if not view.sceneBoundingRect().contains(position):
            return None
        for series in reversed(self.series):
            item = series.curve
            if not item.isVisible():
                continue
            for segment in (item, series.tail):
                if segment is None or not segment.isVisible():
                    continue
                line = segment.curve
                if line.isVisible() and line.mouseShape().contains(line.mapFromScene(position)):
                    return item
                scatter = segment.scatter
                if scatter.isVisible() and len(scatter.pointsAt(scatter.mapFromScene(position))):
                    return item
        return None

    def _highlight_curve(self, curve):
        """Highlight a curve and its legend entry until the pointer moves away."""
        if not self.highlight_button.isChecked():
            curve = None
        previous = self.highlighted_curve
        if previous is curve:
            return
        # Invalidate the previous stroke's footprint before clearing its geometry.
        self.hover_overlay.hide()
        if previous is not None:
            previous.curve.sigPlotChanged.disconnect(self._style_highlighted_curve)
            # Repaint the full stroke when the overlay is hidden.
            view_rect = self.plotWidget.getViewBox().sceneBoundingRect()
            self.plotWidget.viewport().update(self.plotWidget.mapFromScene(view_rect).boundingRect())
        self.highlighted_curve = curve
        self.legend.highlighted_curve = curve
        if curve is not None:
            curve.curve.sigPlotChanged.connect(self._style_highlighted_curve)
        self._style_highlighted_curve()
        self.legend.update()

    def _style_highlighted_curve(self):
        """Mirror the displayed curve in an overlay ignored by auto-ranging."""
        curve = self.highlighted_curve
        if curve is None:
            self.hover_overlay.clear()
            return
        x, y = curve.curve.getData()
        connect = curve.curve.opts["connect"]
        series = next(series for series in self.series if series.curve is curve)
        if series.tail is not None and series.tail.isVisible():
            tail_x, tail_y = series.tail.curve.getData()
            if tail_x is not None:
                if x is None or not len(x):
                    x, y = tail_x, tail_y
                else:
                    x, y = np.concatenate((x, tail_x[1:])), np.concatenate((y, tail_y[1:]))
                connect = "finite"
        pen = QPen(curve.opts["pen"])
        symbol_pen = QPen(pen)
        pen.setWidthF(max(1.0, pen.widthF()) + 2.0)
        symbol = None
        if x is not None:
            finite = np.isfinite(x) & np.isfinite(y)
            if pen.style() == Qt.PenStyle.NoPen or not np.any(finite[:-1] & finite[1:]):
                symbol = curve.opts["symbol"]
        self.hover_overlay.setData(
            x=x, y=y, pen=pen, connect=connect, symbol=symbol,
            symbolSize=curve.opts["symbolSize"], symbolBrush=pen.color(), symbolPen=symbol_pen,
        )
        self.hover_overlay.setY(curve.y())
        self.hover_overlay.show()

    def _show_tooltip(self, position):
        """Show the nearest visible reading with graph-language number formatting."""
        view = self.plotWidget.getPlotItem().vb
        dragging = QApplication.mouseButtons() != Qt.MouseButton.NoButton
        if self.highlight_button.isChecked():
            hovered = None if dragging else self.legend.curve_at(position) or self._curve_at(position)
            self._highlight_curve(hovered)
        best = None
        if not dragging and view.sceneBoundingRect().contains(position):
            best = self._nearest_displayed_point(view, position)
        if best is None:
            self.cursor_point.hide()
            self.point_tooltip.hide()
            return

        series, item, x, y = best
        self.cursor_point.setPos(view.mapSceneToView(item.mapToScene(QPointF(x, y))))
        self.cursor_point.show()
        log_x, log_y = self._log_axes()
        if self._coordinate_mode() or self._subtract_mean() or log_x or log_y:
            x = 10 ** x if log_x else x
            y = 10 ** y if log_y else y
            shown_x = display_decimal(f"{x:.6g}", self.decimal_separator)
            shown_y = display_decimal(f"{y:.6g}", self.decimal_separator)
            reading = f"x = {shown_x} · y = {shown_y}"
        else:
            mode = self.scale_mode.currentData()
            if mode == "reference":
                y = y * series.scale_y + series.reference_y
            elif mode == "normalized":
                y = y / 1e16 / 1e308 if series.exponent < -323 else y * 10.0 ** series.exponent
            unit = self.time_unit.currentText()
            shown_time = display_decimal(f"{x:.4g}", self.decimal_separator)
            shown_value = display_decimal(f"{y:.6g}", self.decimal_separator)
            reading = f"{shown_time} {unit} · {shown_value} {series.unit}".rstrip()
        self.point_tooltip.show_reading(QCursor.pos(), series.label, reading)

    def _nearest_displayed_point(self, view, position):
        """Find a rendered sample within ten pixels of the pointer."""
        pixel_x, pixel_y = view.viewPixelSize()
        if not pixel_x or not pixel_y:
            return None
        best = None
        nearest = 10.0
        bounds = view.sceneBoundingRect()
        for series in reversed(self.series):
            if not series.curve.isVisible():
                continue
            for segment in (series.curve, series.tail):
                if segment is None or not segment.isVisible():
                    continue
                item = segment.curve if segment.curve.isVisible() else segment.scatter
                if not item.isVisible():
                    continue
                x, y = item.getData()
                if x is None or not x.size:
                    continue
                point = item.mapFromScene(position)
                rect = item.mapRectFromScene(bounds)
                on_screen = (x >= rect.left()) & (x <= rect.right()) & (y >= rect.top()) & (y <= rect.bottom())
                distances = np.hypot((x - point.x()) / pixel_x, (y - point.y()) / pixel_y)
                distances = np.where(on_screen & np.isfinite(distances), distances, np.inf)
                index = int(distances.argmin())
                if distances[index] < nearest:
                    nearest = distances[index]
                    best = series, item, float(x[index]), float(y[index])
        return best

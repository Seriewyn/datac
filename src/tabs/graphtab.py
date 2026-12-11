from array import array
from bisect import bisect_left, bisect_right
import csv
from dataclasses import dataclass, field
from io import StringIO
import logging
from math import ceil, floor, isfinite, log10
from pathlib import Path
from time import monotonic

import numpy as np
import pyqtgraph as pg
from pyqtgraph.exporters import Exporter
from PySide6.QtCore import QCoreApplication, QEvent, QIODevice, QMarginsF, QPointF, QRectF, QSaveFile, QSettings, QSignalBlocker, QSize, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QKeySequence, QMouseEvent, QPageLayout, QPageSize, QPainter, QPalette, QPdfWriter, QPen, QShortcut
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel,
    QGraphicsEllipseItem, QGraphicsItem, QMenu,
    QFormLayout, QGraphicsView, QTableWidget, QTableWidgetItem, QToolButton,
    QVBoxLayout, QWidget, QWidgetAction,
)

from acquisition.files import acquisition_export_filename, channel_display_name
from ui.appearance import DARK_BACKGROUND, LIGHT_BACKGROUND, action_icon
from ui.export_buttons import ExportButtons
from ui.file_dialog import choose_file, confirm_file_replacement
from ui.graph_opengl import hardware_viewport
from acquisition.graph_script import write_graph_script
from preferences import dialog_directory, display_decimal, remember_dialog_directory
from tabs.color_picker import CurveColorMenu, color_swatch
from tabs.graph_legend import GRAPH_TEXT_SIZE, GraphLegend
from tabs.math_text import ChannelNameDelegate, ChannelTooltip, matplotlib_label
from tabs.plot_curve import GraphCurve
from tabs.plot_detail import SampleOverview
from tabs.table_style import is_edit_enter, style_table

from localization import bind_choices, bind_text, current_language, tr
from ui.messages import MessageBox


AXIS_LABEL_SIZE = f"{GRAPH_TEXT_SIZE + 1}px"
MARKER_SIZE = 7
CURVE_WIDTH = 1
ALARM_RED = "#f04444"
ALARM_BORDER = "#8b2028"
GRAPH_SAMPLE_BUDGET = 24_000
MIN_SAMPLES_PER_CURVE = 128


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
TIME_UNITS = (("s", 1), ("min", 60), ("h", 3600), ("d", 86400))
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


@dataclass
class GraphSeries:
    """Keep a curve, its channel metadata and the samples used to compute its scale."""
    instrument: str
    number: int
    name: str
    unit: str
    curve: pg.PlotDataItem
    values: array = field(default_factory=lambda: array("d"))
    peak: float = 0.0
    minimum: float = np.inf
    maximum: float = -np.inf
    exponent: int = 0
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
    """Keep the zero label visible while omitting its tick line."""
    def boundingRect(self):
        # The zero label is centered on the left edge of the axis.
        """Leave space for the label centered on the axis origin."""
        return super().boundingRect().adjusted(-12, 0, 0, 0)

    def generateDrawSpecs(self, painter):
        """Remove the zero tick segment from the axis drawing commands."""
        specs = super().generateDrawSpecs(painter)
        if specs is None or 0 not in self.range:
            return specs
        axis, ticks, labels = specs
        origin = 0 if self.range[0] == 0 else self.width()
        return axis, [tick for tick in ticks if abs(tick[1].x() - origin) > 1e-8], labels


class GraphTable(QTableWidget):
    """Edit visibility and the style of selected curves."""
    VISIBILITY_COLUMN = 4
    MARKER_COLUMN = 6
    LINE_STYLE_COLUMN = 7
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
        return QSettings("DATAC", "DATAC").value("clipboard/csv_separator", ",", type=str)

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

    def __init__(self, curve_at, show_curve_menu):
        self.sample_bounds = None
        super().__init__()
        self.curve_at = curve_at
        self.show_curve_menu = show_curve_menu
        self.zoom_drag_cancelled = False
        self.zoom_outline = QColor("#2363ab")
        self.context_actions = ()

    def updateAutoRange(self):
        if self.sample_bounds is None:
            super().updateAutoRange()
            return
        self._autoRangeNeedsUpdate = False
        ranges = {axis: limits for axis, limits, auto, current in zip(
            ("xRange", "yRange"), self.sample_bounds, self.autoRangeEnabled(), self.targetRange(),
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
        self.average_curve = GraphCurve(pen=self.avgPen, antialias=False)
        self.average_curve.setZValue(100)
        self.average_curve.hide()
        self.getViewBox().addItem(self.average_curve)
        self.ctrl.avgParamList.hide()
        self.ctrl.forgetTracesCheck.hide()
        self.ctrl.maxTracesCheck.hide()
        self.ctrl.maxTracesSpin.hide()

    def avgToggled(self, enabled):
        self.recomputeAverages()

    def addAvgCurve(self, curve):
        """Defer recomputing until the graph has updated all the input curves."""

    def recomputeAverages(self):
        if not self.ctrl.averageGroup.isChecked():
            self.average_curve.hide()
            return
        x_values = mean = None
        count = 0
        for curve in self.curves:
            if not curve.isVisible():
                continue
            x, y = curve.getData()
            if y is None or not y.size:
                continue
            if mean is None:
                x_values, mean = x, y.astype(float, copy=True)
                count = 1
            elif y.shape == mean.shape:
                count += 1
                mean *= (count - 1) / count
                mean += y / count
        if mean is None:
            self.average_curve.hide()
            self.average_curve.clear()
        else:
            self.average_curve.setData(x_values, mean)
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

        view = GraphViewBox(self._curve_at, self._show_curve_menu)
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
        plot.getAxis("right").setWidth(16)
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
        self.general_menu = QMenu(tr("General"), menu)
        panel = QWidget()
        fields = QFormLayout(panel)
        action = QWidgetAction(self.general_menu)
        action.setDefaultWidget(panel)
        self.general_menu.addAction(action)
        menu.insertMenu(self._plot_option_actions[0][1], self.general_menu)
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
        self.scale_check = QCheckBox(self._scale_label())
        self.scale_check.setChecked(self.settings.value("graph/scale", True, type=bool))
        self.scale_check.toggled.connect(self._set_scale_enabled)
        fields.addRow(self.scale_check)
        aspect_label = bind_text(QLabel(), "Aspect ratio")
        self.aspect_ratio = QComboBox()
        bind_choices(self.aspect_ratio, (("Auto" if ratio == "auto" else ratio, ratio)
                                         for ratio in ASPECT_RATIOS))
        saved_ratio = self.settings.value("graph/aspect_ratio", "auto", type=str)
        self.aspect_ratio.setCurrentIndex(max(0, self.aspect_ratio.findData(saved_ratio)))
        self.plot_area.set_ratio(ASPECT_RATIOS[self.aspect_ratio.currentData()])
        self.aspect_ratio.currentIndexChanged.connect(self._set_aspect_ratio)
        aspect_label.setBuddy(self.aspect_ratio)
        fields.addRow(aspect_label, self.aspect_ratio)
        self.show_alarms = bind_text(QCheckBox(), "Show alarm markers")
        self.show_alarms.setChecked(self.settings.value("graph/show_alarms", True, type=bool))
        self.show_alarms.toggled.connect(self._set_show_alarms)
        fields.addRow(self.show_alarms)
        time_label = bind_text(QLabel(), "Time unit")
        self.time_unit = QComboBox()
        for unit, seconds in TIME_UNITS:
            self.time_unit.addItem(unit, seconds)
        saved_unit = self.settings.value("graph/time_unit", "min", type=str)
        self.time_unit.setCurrentText(saved_unit if saved_unit in dict(TIME_UNITS) else "min")
        self.time_unit.currentIndexChanged.connect(self._set_time_unit)
        time_label.setBuddy(self.time_unit)
        fields.addRow(time_label, self.time_unit)
        background_label = bind_text(QLabel(), "Background")
        self.background = QComboBox()
        bind_choices(self.background, (("Auto", "auto"), ("White", "white"), ("Black", "black")))
        saved_background = self.settings.value("graph/background", "auto", type=str)
        self.background.setCurrentIndex(max(0, self.background.findData(saved_background)))
        self.background.currentIndexChanged.connect(self._change_background)
        background_label.setBuddy(self.background)
        fields.addRow(background_label, self.background)
        language_label = bind_text(QLabel(), "Language")
        self.language = QComboBox()
        bind_choices(self.language, (("Auto", "auto"), ("English", "en"), ("Français", "fr")))
        saved_language = self.settings.value("graph/language", "auto", type=str)
        self.language.setCurrentIndex(max(0, self.language.findData(saved_language)))
        self.language.currentIndexChanged.connect(self._change_graph_language)
        language_label.setBuddy(self.language)
        fields.addRow(language_label, self.language)
        space_graph_menu(menu, self.palette())
        self.exports = ExportButtons()
        save = bind_text(self.exports.save_image, "Save image")
        save.clicked.connect(self._save_image)
        python_export = bind_text(self.exports.export_code, "Export code")
        python_export.clicked.connect(self._export_python)
        tools.addWidget(self.exports)

        self.table = GraphTable(0, 8)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setColumnHidden(3, not self.scale_check.isChecked())
        style_table(self.table)
        self.table.setItemDelegateForColumn(2, ChannelNameDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for column in (0, 1, 3, 4, 5, 6, 7):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        self._translate_table()
        self.table.setMaximumWidth(1020)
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
        self.highlighted_curve = None
        self.recent_colors = self.settings.value("graph/recent_colors", [], type=list)[:5]
        self.times = []
        self.alarm_indices = []
        self.times_sorted = True
        self.live_ranges = None
        self.live_history = None
        self.display_key = None
        self.render_timer = QTimer(self, interval=100, singleShot=True)
        self.render_timer.timeout.connect(self._render_curves)
        view.sigXRangeChanged.connect(self._schedule_render)
        view.geometryChanged.connect(self._schedule_render)
        plot.ctrl.averageGroup.toggled.connect(self._schedule_render)
        for control in (plot.ctrl.downsampleCheck, plot.ctrl.autoDownsampleCheck):
            control.toggled.connect(self._schedule_render)
        data_tab.scan_channels_changed.connect(self._set_channels)
        data_tab.samples_ready.connect(self._append_samples)
        data_tab.alarm_display_changed.connect(self._render_alarm_markers)
        self.point_tooltip = ChannelTooltip(self)
        tooltip_font = self.point_tooltip.font()
        tooltip_font.setPixelSize(GRAPH_TEXT_SIZE)
        self.point_tooltip.setFont(tooltip_font)
        self.plotWidget.viewport().installEventFilter(self)
        self.plotWidget.scene().sigMouseMoved.connect(self._show_tooltip)
        self.plotWidget.scene().contextMenu.clear()
        self._connect_plot_transforms(plot)
        self._translate_plot_menus(plot)
        self._update_axis_labels()
        self._apply_palette()

    @staticmethod
    def _scale_label():
        """Translate the normalization control independently of the Scale column."""
        return tr("Normalize") if current_language() == "fr" else tr("Scale")

    def _translate_table(self):
        """Update the column labels and per-channel scale tooltip."""
        headers = ("Instrument", "Channel number", "Channel name", "Scale",
                   "Show", "Color", "Marker", "Linestyle")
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
        for column, width in ((0, 140), (1, 125), (3, 65), (4, 55), (5, 60), (6, 110), (7, 125)):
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
        self.scale_check.setText(self._scale_label())
        self._translate_table()
        for row, series in enumerate(self.series):
            button = self.table.cellWidget(row, 5).findChild(QToolButton)
            previous_menu = button.menu()
            self._install_color_menu(series, button)
            previous_menu.deleteLater()
        plot = self.plotWidget.getPlotItem()
        self._translate_plot_menus(plot)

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

        _, downsample, *_ = plot.ctrlMenu.actions()
        plot.ctrlMenu.removeAction(downsample)
        plot.ctrl.phasemapCheck.hide()
        names = ("Transforms", "Average", "Alpha", "Grid")
        self._plot_option_actions = tuple(zip(names, plot.ctrlMenu.actions()))
        for name, action in self._plot_option_actions:
            menu.addAction(action)
            if name == "Average":
                submenu = action.menu()
                submenu.removeAction(submenu.actions()[0])
                panel = QWidget()
                layout = QVBoxLayout(panel)
                self.average_check = bind_text(QCheckBox(), "Average visible curves")
                bind_text(self.average_check, "Average visible curves point by point.", "setToolTip")
                self.average_check.setChecked(plot.ctrl.averageGroup.isChecked())
                self.average_check.toggled.connect(plot.ctrl.averageGroup.setChecked)
                plot.ctrl.averageGroup.toggled.connect(self.average_check.setChecked)
                layout.addWidget(self.average_check)
                widget_action = QWidgetAction(submenu)
                widget_action.setDefaultWidget(panel)
                submenu.addAction(widget_action)

    def _hide_plot_context_actions(self):
        for action in self.plotWidget.getViewBox().context_actions:
            action.setVisible(False)

    def _translate_plot_menus(self, plot):
        """Translate the graph actions and the controls in their submenus."""
        menu = plot.getViewBox().menu
        menu.viewAll.setText(tr("Reset view"))
        self.show_all_action.setText(tr("Show all curves"))
        self.general_menu.setTitle(tr("General"))
        plot.ctrl.retranslateUi(plot.ctrlMenu)
        for source, action in self._plot_option_actions:
            action.setText(QCoreApplication.translate("PlotItem", source))
        self.average_check.setText(tr("Average visible curves"))
        self.average_check.setToolTip(tr("Average visible curves point by point."))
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
        for side in ("bottom", "left"):
            self.plotWidget.getAxis(side).set_decimal_separator(self.decimal_separator)
        self._update_axis_labels()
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
        scaled = self.scale_check.isChecked()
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
        for side, label in (("bottom", x_label), ("left", y_label)):
            self.plotWidget.setLabel(side, label, **{"font-size": AXIS_LABEL_SIZE})
            # Reposition the label even if the axis geometry did not change.
            self.plotWidget.getAxis(side).resizeEvent()
        self.plotWidget.setLimits(xMin=self._default_x_min if mode == "phase" or log_x else 0)

    def _set_scale_enabled(self, enabled):
        """Persist scaling, update the table and redraw the data and legend."""
        self.settings.setValue("graph/scale", enabled)
        self.table.setColumnHidden(3, not enabled)
        self._update_axis_labels()
        self.cursor_point.hide()
        self._reset_live_y_range()
        self._render_curves()
        self._refresh_legend()
        self.plotWidget.getViewBox().enableAutoRange(axis="y")

    def _set_aspect_ratio(self):
        """Persist the plot shape and apply it to the on-screen plot."""
        selected = self.aspect_ratio.currentData()
        self.settings.setValue("graph/aspect_ratio", selected)
        self.plot_area.set_ratio(ASPECT_RATIOS[selected])

    def _reset_view(self):
        self.live_ranges = None
        self.plotWidget.getViewBox().enableAutoRange()
        self._render_curves()

    def _reset_live_y_range(self):
        if self.live_ranges is not None:
            self.live_ranges = self.live_ranges[0], None

    def _set_time_unit(self):
        """Persist the time unit and redraw samples in that unit."""
        self.settings.setValue("graph/time_unit", self.time_unit.currentText())
        self._update_axis_labels()
        self._refresh_legend()
        self.cursor_point.hide()
        if self.live_ranges is not None:
            self.live_ranges = None, self.live_ranges[1]
        self._render_curves()
        self.plotWidget.getViewBox().enableAutoRange(axis="x")

    def _save_image(self):
        """Choose an output path and save the current plot as an image or vector file."""
        filters = {tr(label): extension for label, extension in IMAGE_FILTERS.items()}
        acquisition = self.data_tab.acquisition
        source = acquisition.source if acquisition is not None else None
        worker = self.data_tab.worker
        if source is None and worker is not None and worker.acquisition is acquisition:
            source = worker.path
        suggested_name = acquisition_export_filename(source, "img.png")
        filename, selected = choose_file(
            self, tr("Save graph"), dialog_directory(self.settings, IMAGE_DIRECTORY),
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
        acquisition = self.data_tab.acquisition
        if (acquisition is None or not acquisition.samples or acquisition.source is None
                or not acquisition.source.is_file() or acquisition.source_rows < len(acquisition.samples)):
            MessageBox.information(self, tr("Export code"),
                                    tr("Save the acquisition file before exporting the Python code."))
            return
        filename, _ = choose_file(
            self, tr("Export code"),
            dialog_directory(self.settings, PYTHON_DIRECTORY),
            tr("Python files (*.py)"), save=True, confirm_overwrite=False,
            suggested_name=acquisition_export_filename(acquisition.source, "code.py"),
        )
        if not filename:
            return
        path = Path(filename).absolute()
        if path.suffix.casefold() != ".py":
            path = Path(str(path) + ".py")
        if not confirm_file_replacement(self, path):
            return
        try:
            write_graph_script(path, acquisition, self._python_plot_options())
        except OSError as exc:
            MessageBox.warning(self, tr("Graph export failed"), str(exc))
        else:
            remember_dialog_directory(self.settings, PYTHON_DIRECTORY, path)

    def _python_plot_options(self):
        """Capture visible curve styles, scales, axis limits and graph preferences."""
        self._render_curves()
        view = self.plotWidget.getViewBox()
        view.updateAutoRange()
        x_limits, y_limits = view.viewRange()
        log_x, log_y = self._log_axes()
        if log_x:
            x_limits = [10 ** limit for limit in x_limits]
        if log_y:
            y_limits = [10 ** limit for limit in y_limits]
        size = self.plotWidget.viewport().size()
        scaled = self.scale_check.isChecked()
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
            })
        return {
            "CURVES": curves,
            "SECONDS_PER_UNIT": self.time_unit.currentData(),
            "DECIMAL_SEPARATOR": self.decimal_separator,
            "X_LABEL": self.plotWidget.getAxis("bottom").labelText,
            "Y_LABEL": self.plotWidget.getAxis("left").labelText,
            "X_LIMITS": tuple(map(float, x_limits)),
            "Y_LIMITS": tuple(map(float, y_limits)),
            "AUTO_RANGE": tuple(map(bool, view.state["autoRange"])),
            "SCALE_ENABLED": scaled,
            "COORDINATE_MODE": self._coordinate_mode(),
            "SUBTRACT_MEAN": self._subtract_mean(),
            "LOG_AXES": (log_x, log_y),
            "GRID_AXES": (self.plotWidget.getPlotItem().ctrl.xGridCheck.isChecked(),
                          self.plotWidget.getPlotItem().ctrl.yGridCheck.isChecked()),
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
        self._render_curves()
        try:
            self._render_curves(full=True)
            self._write_image(path)
        finally:
            self._render_curves()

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
        self.times.clear()
        self.alarm_indices = [[] for _ in channels]
        self.alarm_markers.clear()
        self.alarm_strokes.clear()
        self.times_sorted = True
        self.live_ranges = None
        self.live_history = None
        self.display_key = None
        self.cursor_point.hide()
        view = self.plotWidget.getViewBox()
        view.sample_bounds = None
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
            self.series.append(series)
            self._add_controls(row, series, color)

        if len(channels) - first_row > 1:
            self.table.setSpan(first_row, 0, len(channels) - first_row, 1)
        self._resize_table_controls()
        self._refresh_legend()
        self.plotWidget.getPlotItem().recomputeAverages()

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
        self._reset_live_y_range()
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
        self._reset_live_y_range()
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
        details = [series.factor] if self.scale_check.isChecked() else []
        unit = series.unit.strip()
        if self._coordinate_mode() in ("derivative", "phase"):
            inverse_time = f"{self.time_unit.currentText()}⁻¹"
            unit = f"{unit}·{inverse_time}" if unit else inverse_time
        if unit:
            details.append(unit)
        return f"{series.label} ({', '.join(details)})" if details else series.label

    def _schedule_render(self):
        if self.isVisible() and self.times and not self.render_timer.isActive():
            self.render_timer.start()

    def _append_samples(self, samples, values, codes):
        """Store complete batches and refresh the visible plot at its own cadence."""
        if not self.series or values.shape[1] != len(self.series):
            return
        first = len(self.times)
        elapsed = [sample.minutes * 60 for sample in samples]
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
        for series, column, low, high in zip(self.series, finite_values.T, minima, maxima):
            series.values.frombytes(column.tobytes())
            series.minimum = min(series.minimum, low)
            series.maximum = max(series.maximum, high)
            if series.minimum <= series.maximum:
                series.peak = max(abs(series.minimum), abs(series.maximum))
        self._schedule_render()

    @staticmethod
    def _normalize(values, exponent):
        # Keep the divisor representable for the smallest subnormal values.
        """Apply the scale exponent without underflowing the divisor."""
        if exponent < -323:
            return values * 1e308 * 1e16
        return values / 10.0 ** exponent

    def _visible_time_indices(self):
        view = self.plotWidget.getViewBox()
        if not self.times_sorted or view.autoRangeEnabled()[0] or self._coordinate_mode() or self._log_axes()[0]:
            return 0, len(self.times)
        low, high = view.viewRange()[0]
        unit = self.time_unit.currentData()
        return (max(0, bisect_left(self.times, low * unit) - 1),
                min(len(self.times), bisect_right(self.times, high * unit) + 1))

    def _update_sample_bounds(self, visible, unit, scaled):
        """Fit auto axes to running extrema, growing live ranges only at their edges."""
        view = self.plotWidget.getViewBox()
        if not visible or not self.times:
            view.sample_bounds = (None, None)
            return
        extrema = [self._normalize(np.array([series.minimum, series.maximum]), series.exponent)
                   if scaled else (series.minimum, series.maximum)
                   for series in visible if series.minimum <= series.maximum]
        y_bounds = (min(pair[0] for pair in extrema), max(pair[1] for pair in extrema)) if extrema else None
        bounds = ((self.times[0] / unit, self.times[-1] / unit), y_bounds)
        live = self.data_tab.worker is not None
        previous = self.live_ranges or (None, None)
        ranges = []
        for axis, (limits, current) in enumerate(zip(bounds, previous)):
            if limits is None:
                ranges.append(None)
                continue
            low, high = limits
            if live and current is not None and current[0] <= low <= high < current[1]:
                ranges.append(current)
                continue
            if live and current is not None:
                low, high = min(low, current[0]), max(high, current[1])
            if axis == 0:
                span = max(high - low, 1 / unit)
                ranges.append((low, low + span * (1.5 if live else 1.02)))
            else:
                span = high - low
                padding = span * (0.25 if live else 0.02) if span else max(abs(high) * 0.05, 0.001)
                ranges.append((low - padding, high + padding))
        self.live_ranges = tuple(ranges) if live else None
        view.sample_bounds = tuple(ranges)
        view.updateAutoRange()

    def _render_curves(self, *, full=False):
        """Prepare bounded display data, retaining exact data for transforms and exports."""
        view = self.plotWidget.getViewBox()
        plot = self.plotWidget.getPlotItem()
        scaled = self.scale_check.isChecked()
        unit = self.time_unit.currentData()
        visible = []
        scale_changed = False
        for row, series in enumerate(self.series):
            exponent = floor(log10(series.peak)) if series.peak else 0
            if exponent != series.exponent:
                series.exponent = exponent
                self.table.item(row, 3).setText(series.factor)
                scale_changed = True
            if series.curve.isVisible():
                visible.append(series)

        transform = self._coordinate_mode(), self._subtract_mean(), self._log_axes()
        time_plot = self.times_sorted and not (transform[0] or transform[1] or any(transform[2]))
        use_overview = (time_plot and not full and not plot.ctrl.averageGroup.isChecked()
                        and not plot.ctrl.downsampleCheck.isChecked())
        restore_auto_range = False
        if time_plot and not full and not plot.ctrl.averageGroup.isChecked():
            if scale_changed and scaled:
                self._reset_live_y_range()
            self._update_sample_bounds(visible, unit, scaled)
        elif not full:
            self.live_ranges = None
            restore_auto_range = view.sample_bounds is not None
            view.sample_bounds = None

        start, stop = self._visible_time_indices() if use_overview else (0, len(self.times))
        budget = max(64, min(int(view.width()) * 2, GRAPH_SAMPLE_BUDGET // max(1, len(visible))))
        live_tail = use_overview and self.data_tab.worker is not None and view.autoRangeEnabled()[0] and stop > start
        history_stop = stop
        if live_tail:
            now = monotonic()
            if self.live_history is None or now >= self.live_history[1]:
                # Leave the latest batch in the part of the curve updated between overviews.
                self.live_history = max(start, stop - 1), now + 1
            history_stop = self.live_history[0]
        elif not full:
            self.live_history = None
        key = (full, use_overview, live_tail, start, stop, history_stop,
               budget if use_overview else None, scaled, unit, transform,
               tuple((id(series), series.exponent if scaled else 0) for series in visible))
        if key == self.display_key:
            return
        self.display_key = key
        tail_budget = max(64, budget // 4)
        for series in visible:
            exponent = series.exponent if scaled else 0
            history_key = (start, history_stop, budget if use_overview else None, unit, exponent)
            if history_key != series.history_key:
                self._set_curve_samples(series, series.curve, start, history_stop, unit, exponent,
                                        budget if use_overview else None)
                series.history_key = history_key
            if live_tail:
                if series.tail is None:
                    options = series.curve.opts
                    series.tail = GraphCurve(optimize_display=False, antialias=False, pen=options["pen"],
                                             symbol=options["symbol"], symbolSize=options["symbolSize"],
                                             symbolBrush=options["symbolBrush"], symbolPen=options["symbolPen"])
                    series.tail.setParentItem(series.curve)
                tail_start = max(start, history_stop - 1)
                self._set_curve_samples(series, series.tail, tail_start, stop, unit, exponent, tail_budget)
                series.tail.show()
            elif series.tail is not None:
                series.tail.hide()
        if scale_changed:
            self._refresh_legend()
        plot.recomputeAverages()
        if restore_auto_range:
            view.updateAutoRange()
        self._render_alarm_markers(full=full)
        if self.highlighted_curve is not None:
            self._style_highlighted_curve()

    def _set_curve_samples(self, series, curve, start, stop, unit, exponent, budget=None):
        if budget is not None and stop - start > budget:
            indices = series.overview.indices(series.values, start, stop, budget)
            times = np.fromiter((self.times[index] for index in indices), dtype=float)
            values = np.fromiter((series.values[index] for index in indices), dtype=float)
        else:
            times = np.asarray(self.times[start:stop])
            values = np.asarray(series.values[start:stop])
        curve.setData(times / unit, self._normalize(values, exponent) if exponent else values)

    def _set_show_alarms(self, enabled):
        self.settings.setValue("graph/show_alarms", enabled)
        self._render_alarm_markers()

    def _render_alarm_markers(self, *, full=False):
        if (not self.show_alarms.isChecked() or not self.data_tab.alarms_enabled
                or self._coordinate_mode() or self._subtract_mean()):
            self.alarm_strokes.hide()
            self.alarm_markers.hide()
            return
        first, stop = (0, len(self.times)) if full else self._visible_time_indices()
        last = len(self.times) - 1
        visible_count = sum(series.curve.isVisible() for series in self.series)
        budget = max(64, GRAPH_SAMPLE_BUDGET // max(1, 4 * visible_count))
        scale = self.scale_check.isChecked()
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
                x = np.asarray([self.times[index] for index in sample_indices]) / seconds_per_unit
                y = np.asarray([series.values[index] for index in sample_indices])
                if scale:
                    y = self._normalize(y, series.exponent)
                return self._alarm_axis(x, log_x), self._alarm_axis(y, log_y)

            x, y = coordinates(displayed)
            valid = np.isfinite(x) & np.isfinite(y)
            point_x.extend(x[valid])
            point_y.extend(y[valid])
            if (row not in self.data_tab.alarm_channels
                    or series.curve.opts["pen"].style() == Qt.PenStyle.NoPen):
                continue

            # Only segments incident on an out-of-range sample can cross a limit.
            starts = np.union1d(displayed[displayed < last], displayed[displayed > first] - 1)
            x0, y0 = coordinates(starts)
            x1, y1 = coordinates(starts + 1)
            valid = np.isfinite(x0) & np.isfinite(x1) & np.isfinite(y0) & np.isfinite(y1)
            x0, y0, x1, y1 = x0[valid], y0[valid], x1[valid], y1[valid]
            _, _, minimum, maximum = self.data_tab.alarm_channels[row]
            for limit, lower in ((minimum, True), (maximum, False)):
                if limit is None:
                    continue
                threshold = self._normalize(limit, series.exponent) if scale else limit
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
        self.hover_overlay.show()

    def _show_tooltip(self, position):
        """Show the nearest visible reading with graph-language number formatting."""
        view = self.plotWidget.getPlotItem().vb
        dragging = QApplication.mouseButtons() != Qt.MouseButton.NoButton
        if self.highlight_button.isChecked():
            hovered = None if dragging else self.legend.curve_at(position) or self._curve_at(position)
            self._highlight_curve(hovered)
        if dragging or not self.times or not view.sceneBoundingRect().contains(position):
            self.cursor_point.hide()
            self.point_tooltip.hide()
            return
        point = view.mapSceneToView(position)
        log_axes = self._log_axes()
        if self._coordinate_mode() or self._subtract_mean() or any(log_axes):
            self._show_transformed_point(point, view.viewPixelSize(), log_axes)
            return
        seconds_per_unit = self.time_unit.currentData()
        index = self._nearest_time(point.x() * seconds_per_unit)
        candidates = [
            (float(self._normalize(series.values[index], series.exponent))
             if self.scale_check.isChecked() else series.values[index], series)
            for series in self.series if series.curve.isVisible() and isfinite(series.values[index])
        ]
        if not candidates:
            self.cursor_point.hide()
            self.point_tooltip.hide()
            return
        normalized, series = min(candidates, key=lambda candidate: abs(candidate[0] - point.y()))
        time = self.times[index] / seconds_per_unit
        value = series.values[index]
        self.cursor_point.setPos(time, normalized)
        self.cursor_point.show()
        unit = self.time_unit.currentText()
        shown_time = display_decimal(f"{time:.4g}", self.decimal_separator)
        shown_value = display_decimal(f"{value:.6g}", self.decimal_separator)
        reading = f"{shown_time} {unit} · {shown_value} {series.unit}".rstrip()
        self.point_tooltip.show_reading(QCursor.pos(), series.label, reading)

    def _nearest_time(self, elapsed):
        if not self.times_sorted:
            return int(np.abs(np.asarray(self.times) - elapsed).argmin())
        after = min(bisect_left(self.times, elapsed), len(self.times) - 1)
        before = max(0, after - 1)
        nearest = before if elapsed - self.times[before] <= self.times[after] - elapsed else after
        return bisect_left(self.times, self.times[nearest])

    def _show_transformed_point(self, point, pixel_size, log_axes):
        """Find the nearest plotted point when the axes no longer show raw measurements."""
        best = None
        for series in self.series:
            if not series.curve.isVisible():
                continue
            x, y = series.curve.curve.getData()
            if x is None or not x.size:
                continue
            distances = np.hypot((x - point.x()) / pixel_size[0], (y - point.y()) / pixel_size[1])
            index = int(np.argmin(np.where(np.isfinite(distances), distances, np.inf)))
            distance = distances[index]
            if isfinite(distance) and (best is None or distance < best[0]):
                best = (distance, x[index], y[index], series.label)
        if best is None:
            self.cursor_point.hide()
            self.point_tooltip.hide()
            return
        _, x, y, label = best
        self.cursor_point.setPos(x, y)
        self.cursor_point.show()
        x, y = (10 ** coordinate if logarithmic else coordinate
                for coordinate, logarithmic in zip((x, y), log_axes))
        shown_x = display_decimal(f"{x:.6g}", self.decimal_separator)
        shown_y = display_decimal(f"{y:.6g}", self.decimal_separator)
        self.point_tooltip.show_reading(QCursor.pos(), label, f"x = {shown_x} · y = {shown_y}")

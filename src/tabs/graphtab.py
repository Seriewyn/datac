from dataclasses import dataclass, field
from datetime import datetime
from math import ceil, floor, isfinite, log10
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from pyqtgraph.exporters import Exporter
from pyqtgraph.GraphicsScene.exportDialog import ExportDialog
from PySide6.QtCore import QCoreApplication, QEvent, QIODevice, QMarginsF, QPointF, QRectF, QSaveFile, QSettings, QSize, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QStyle, QTreeWidgetItemIterator,
    QTableWidget, QTableWidgetItem, QToolButton,
    QVBoxLayout, QWidget,
)

from acquisition.files import acquisition_export_filename, channel_display_name
from ui.appearance import DARK_BACKGROUND, LIGHT_BACKGROUND, action_icon
from ui.file_dialog import choose_file, confirm_file_replacement
from acquisition.graph_script import write_graph_script
from preferences import dialog_directory, display_decimal, remember_dialog_directory
from tabs.color_picker import CurveColorMenu, color_swatch
from tabs.graph_legend import GRAPH_TEXT_SIZE, GraphLegend
from tabs.math_text import ChannelNameDelegate, ChannelTooltip, matplotlib_label
from tabs.table_style import is_edit_enter, style_table

from localization import bind_choices, bind_text, current_language, tr
from ui.messages import MessageBox


AXIS_LABEL_SIZE = f"{GRAPH_TEXT_SIZE + 1}px"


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
    values: list[float] = field(default_factory=list)
    peak: float = 0.0
    exponent: int = 0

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


class GraphExportDialog(ExportDialog):
    """Translate the pyqtgraph export dialog and theme its selection outline."""
    def updateItemList(self, select=None):
        """Populate exportable items and update their labels."""
        super().updateItemList(select)
        self._translate_items()

    def _translate_items(self):
        """Translate the scene, plot and view names in the export tree."""
        iterator = QTreeWidgetItemIterator(self.ui.itemTree)
        while (item := iterator.value()) is not None:
            if isinstance(item.gitem, pg.ViewBox):
                source = "ViewBox"
            elif isinstance(item.gitem, pg.PlotItem):
                source = "Plot"
            else:
                source = "Entire Scene"
            item.setText(0, tr(source))
            iterator += 1

    def retranslate(self):
        """Refresh export controls and format names for the current interface language."""
        self.ui.retranslateUi(self)
        self._translate_items()
        for index in range(self.ui.formatList.count()):
            item = self.ui.formatList.item(index)
            item.setText(QCoreApplication.translate("Exporter", item.expClass.Name))

    def show(self, item=None):
        """Theme the export area outline before showing the dialog."""
        self.selectBox.setPen(pg.mkPen(self.palette().highlight().color(), width=3,
                                      style=Qt.PenStyle.DashLine))
        super().show(item)


class GraphTable(QTableWidget):
    """Apply keyboard shortcuts to selected curve visibility cells."""
    VISIBILITY_COLUMN = 4

    def keyPressEvent(self, event):
        checked = is_edit_enter(event)
        if not checked and event.key() not in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            super().keyPressEvent(event)
            return
        for item in self.selectedItems():
            if item.column() == self.VISIBILITY_COLUMN:
                container = self.cellWidget(item.row(), item.column())
                checkbox = container.findChild(QCheckBox)
                if checkbox.isEnabled():
                    checkbox.setChecked(checked)
        event.accept()


class GraphTab(QWidget):
    """Plot recorded or live channel data and manage presentation and exports."""
    def __init__(self, data_tab, parent=None):
        """Build the plot, channel controls and legend, then connect acquisition signals."""
        super().__init__(parent)
        self.data_tab = data_tab
        self.settings = QSettings("DATAC", "DATAC")
        self.graph_language = self._preferred_graph_language()
        self.decimal_separator = "," if self.graph_language == "fr" else "."

        page = QHBoxLayout(self)
        page.addStretch(1)
        content = QWidget()
        layout = QVBoxLayout(content)
        page.addWidget(content, stretch=18)
        page.addStretch(1)

        self.plotWidget = pg.PlotWidget(axisItems={
            "bottom": TimeAxis("bottom", self.decimal_separator),
            "left": DecimalAxis("left", self.decimal_separator),
        })
        plot_frame = QWidget()
        plot_layout = QVBoxLayout(plot_frame)
        plot_layout.setContentsMargins(12, 12, 12, 12)
        self.expand_button = QToolButton()
        self.expand_button.setCheckable(True)
        plot_layout.addWidget(self.expand_button, alignment=Qt.AlignmentFlag.AlignRight)
        plot_layout.addWidget(self.plotWidget)
        layout.addWidget(plot_frame, stretch=3)
        plot = self.plotWidget.getPlotItem()
        plot.setLimits(xMin=0)
        for side in ("top", "right"):
            plot.showAxis(side)
            plot.getAxis(side).setStyle(showValues=False, tickLength=0)
        plot.getAxis("top").setHeight(16)
        plot.getAxis("right").setWidth(16)
        for axis in ("bottom", "left"):
            plot.getAxis(axis).enableAutoSIPrefix(False)

        self.legend = GraphLegend()
        plot.layout.addItem(self.legend, 4, 1)

        options_panel = QWidget()
        options = QHBoxLayout(options_panel)
        options.setContentsMargins(0, 0, 0, 0)
        self.grid_check = bind_text(QCheckBox(), "Grid")
        self.grid_check.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.grid_check.setChecked(self.settings.value("graph/grid", False, type=bool))
        plot.showGrid(x=self.grid_check.isChecked(), y=self.grid_check.isChecked())
        self.grid_check.toggled.connect(self._set_grid_enabled)
        options.addWidget(self.grid_check)
        self.scale_check = QCheckBox(self._scale_label())
        self.scale_check.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.scale_check.setChecked(self.settings.value("graph/scale", True, type=bool))
        self._set_value_axis_label()
        self.scale_check.toggled.connect(self._set_scale_enabled)
        options.addWidget(self.scale_check)
        time_label = bind_text(QLabel(), "Time unit")
        self.time_unit = QComboBox()
        for unit, seconds in TIME_UNITS:
            self.time_unit.addItem(unit, seconds)
        saved_unit = self.settings.value("graph/time_unit", "min", type=str)
        self.time_unit.setCurrentText(saved_unit if saved_unit in dict(TIME_UNITS) else "min")
        self._set_time_axis_label()
        self.time_unit.currentIndexChanged.connect(self._set_time_unit)
        time_label.setBuddy(self.time_unit)
        options.addWidget(time_label)
        options.addWidget(self.time_unit)
        background_label = bind_text(QLabel(), "Background")
        self.background = QComboBox()
        bind_choices(self.background, (("Auto", "auto"), ("White", "white"), ("Black", "black")))
        saved_background = self.settings.value("graph/background", "auto", type=str)
        self.background.setCurrentIndex(max(0, self.background.findData(saved_background)))
        self.background.currentIndexChanged.connect(self._change_background)
        background_label.setBuddy(self.background)
        options.addWidget(background_label)
        options.addWidget(self.background)
        language_label = bind_text(QLabel(), "Language")
        self.language = QComboBox()
        bind_choices(self.language, (("Auto", "auto"), ("English", "en"), ("Français", "fr")))
        saved_language = self.settings.value("graph/language", "auto", type=str)
        self.language.setCurrentIndex(max(0, self.language.findData(saved_language)))
        self.language.currentIndexChanged.connect(self._change_graph_language)
        language_label.setBuddy(self.language)
        options.addWidget(language_label)
        options.addWidget(self.language)
        options.addStretch()
        exports = QVBoxLayout()
        exports.setSpacing(3)
        save = bind_text(QPushButton(), "Save image")
        save.clicked.connect(self._save_image)
        exports.addWidget(save)
        python_export = bind_text(QPushButton(), "Export Python code")
        python_export.clicked.connect(self._export_python)
        exports.addWidget(python_export)
        options.addLayout(exports)
        layout.addWidget(options_panel)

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
        table_row = QHBoxLayout(table_panel)
        table_row.setContentsMargins(0, 0, 0, 0)
        table_row.addStretch()
        table_row.addWidget(self.table, stretch=1)
        table_row.addStretch()
        layout.addWidget(table_panel, stretch=2)

        def set_plot_expanded(expanded):
            options_panel.setVisible(not expanded)
            table_panel.setVisible(not expanded)
            page.setStretch(0, 0 if expanded else 1)
            page.setStretch(2, 0 if expanded else 1)
            self._update_expand_button()

        self.expand_button.toggled.connect(set_plot_expanded)
        self._update_expand_button()

        self.cursor_point = pg.ScatterPlotItem(size=9, brush="w", pen="k")
        self.plotWidget.addItem(self.cursor_point, ignoreBounds=True)

        self.series = []
        self.recent_colors = self.settings.value("graph/recent_colors", [], type=list)[:5]
        self.times = []
        self.start_time = None
        self.render_timer = QTimer(self, interval=50, singleShot=True)
        self.render_timer.timeout.connect(self._render_curves)
        data_tab.scan_channels_changed.connect(self._set_channels)
        data_tab.dataSignal.connect(self._append_sample)
        self.point_tooltip = ChannelTooltip(self)
        tooltip_font = self.point_tooltip.font()
        tooltip_font.setPixelSize(GRAPH_TEXT_SIZE)
        self.point_tooltip.setFont(tooltip_font)
        self.plotWidget.viewport().installEventFilter(self)
        self.plotWidget.scene().sigMouseMoved.connect(self._show_tooltip)
        scene = self.plotWidget.scene()
        scene.contextMenu[0].triggered.disconnect(scene.showExportDialog)
        scene.contextMenu[0].triggered.connect(self._show_export_options)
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
        for column, width in ((0, 140), (1, 125), (3, 65), (4, 55), (5, 60), (6, 95), (7, 105)):
            if column in controls:
                width = max(width, controls[column].width() + 1)
            header.resizeSection(column, max(width, header.sectionSizeHint(column)))
        rows = self.table.verticalHeader()
        rows.resetDefaultSectionSize()
        if controls:
            rows.setDefaultSectionSize(max(rows.defaultSectionSize(), max(size.height() for size in controls.values()) + 1))

    def retranslate(self):
        """Refresh graph labels, menus and color controls after an interface language change."""
        self._update_expand_button()
        self.scale_check.setText(self._scale_label())
        self._translate_table()
        for row, series in enumerate(self.series):
            button = self.table.cellWidget(row, 5).findChild(QToolButton)
            previous_menu = button.menu()
            self._install_color_menu(series, button)
            previous_menu.deleteLater()
        plot = self.plotWidget.getPlotItem()
        plot.autoBtn.setToolTip(tr("Reset plot view"))
        self._translate_plot_menus(plot)

    def _update_expand_button(self):
        """Show the icon and accessible action for the current plot layout."""
        expanded = self.expand_button.isChecked()
        icon = (QStyle.StandardPixmap.SP_TitleBarNormalButton if expanded
                else QStyle.StandardPixmap.SP_TitleBarMaxButton)
        self.expand_button.setIcon(self.expand_button.style().standardIcon(icon))
        label = tr("Restore graph layout" if expanded else "Expand graph")
        self.expand_button.setToolTip(label)
        self.expand_button.setAccessibleName(label)

    def _translate_plot_menus(self, plot):
        """Translate pyqtgraph menus while preserving edited axis limits."""
        translate = QCoreApplication.translate
        menu = plot.getViewBox().menu
        view_context = "ViewBox"
        menu.setTitle(translate(view_context, "ViewBox options"))
        menu.viewAll.setText(translate(view_context, "View All"))
        _, x_axis, y_axis, mouse_mode = menu.actions()
        for axis, action, controls in zip("XY", (x_axis, y_axis), menu.ctrl):
            action.setText(f"{axis} {translate(view_context, 'axis')}")
            fields = (controls.minText, controls.maxText)
            values = [field.text() for field in fields]
            controls.retranslateUi(action.menu().actions()[0].defaultWidget())
            for field, value in zip(fields, values):
                field.setText(value)
        mouse_mode.setText(translate(view_context, "Mouse Mode"))
        for action, source in zip(menu.mouseModes, ("3 button", "1 button")):
            action.setText(translate(view_context, source))

        plot.ctrl.retranslateUi(plot.ctrlMenu)
        plot.ctrlMenu.setTitle(translate("PlotItem", "Plot Options"))
        for action, source in zip(plot.ctrlMenu.actions(),
                                  ("Transforms", "Downsample", "Average", "Alpha", "Grid", "Points")):
            action.setText(translate("PlotItem", source))

        scene = self.plotWidget.scene()
        scene.contextMenu[0].setText(translate("GraphicsScene", "Export..."))
        if scene.exportDialog is not None:
            scene.exportDialog.retranslate()

    def _show_export_options(self):
        """Open the localized pyqtgraph export dialog."""
        scene = self.plotWidget.scene()
        if scene.exportDialog is None:
            scene.exportDialog = GraphExportDialog(scene)
        scene.showExportDialog()

    def changeEvent(self, event):
        """Refresh graph colors when the Qt palette changes."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "series"):
            self._apply_palette()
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
        foreground = QColor("#e6e8ed" if dark else "#202328")
        self.plotWidget.setBackground(background)
        self.cursor_point.setBrush(foreground)
        self.cursor_point.setPen(background)
        auto_button = self.plotWidget.getPlotItem().autoBtn
        auto_button.setPixmap(action_icon(self.palette(), "retry", size=14).pixmap(14, 14))
        auto_button.setToolTip(tr("Reset plot view"))
        for side in ("left", "right", "top", "bottom"):
            axis = self.plotWidget.getAxis(side)
            axis.setPen(QColor("#9398a1" if dark else "#68717d"))
            axis.setTextPen(foreground)
        self.legend.set_text_color(foreground)

    def _change_background(self):
        """Save the background preference and update the plot palette."""
        self.settings.setValue("graph/background", self.background.currentData())
        self._apply_palette()

    def _set_grid_enabled(self, enabled):
        """Save grid visibility and apply it to both axes."""
        self.settings.setValue("graph/grid", enabled)
        self.plotWidget.showGrid(x=enabled, y=enabled)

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
        self._set_time_axis_label()
        self._set_value_axis_label()
        self.point_tooltip.hide()

    def _set_value_axis_label(self):
        """Label the vertical axis according to the scaling option."""
        label = "Normalized value" if self.scale_check.isChecked() else "Value"
        self.plotWidget.setLabel("left", tr(label, language=self.graph_language),
                                 **{"font-size": AXIS_LABEL_SIZE})
        # A text change can leave the axis geometry unchanged and skip label positioning.
        self.plotWidget.getAxis("left").resizeEvent()

    def _set_scale_enabled(self, enabled):
        """Persist scaling, update the table and redraw the data and legend."""
        self.settings.setValue("graph/scale", enabled)
        self.table.setColumnHidden(3, not enabled)
        self._set_value_axis_label()
        self.cursor_point.clear()
        self._render_curves()
        self._refresh_legend()
        self.plotWidget.getViewBox().enableAutoRange(axis="y")

    def _set_time_axis_label(self):
        """Label the time axis in the graph language and selected unit."""
        self.plotWidget.setLabel(
            "bottom", tr("Time ({unit})", language=self.graph_language, unit=self.time_unit.currentText()),
            **{"font-size": AXIS_LABEL_SIZE},
        )
        self.plotWidget.getAxis("bottom").resizeEvent()

    def _set_time_unit(self):
        """Persist the time unit and redraw samples in that unit."""
        self.settings.setValue("graph/time_unit", self.time_unit.currentText())
        self._set_time_axis_label()
        self.cursor_point.clear()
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
            MessageBox.information(self, tr("Export Python code"),
                                    tr("Save the acquisition file before exporting the Python code."))
            return
        filename, _ = choose_file(
            self, tr("Export Python code"),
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
            "SHOW_GRID": self.grid_check.isChecked(),
            "LEGEND_COLUMNS": max(1, len(self.legend.column_widths)),
            "BACKGROUND": self.plotWidget.backgroundBrush().color().name(),
            "FOREGROUND": self.legend.text_color.name(),
            "FIGURE_SIZE": (size.width() / 96, size.height() / 96),
        }

    def _export_image(self, path):
        """Render to a temporary output and commit the image atomically."""
        self.render_timer.stop()
        self._render_curves()
        self.cursor_point.clear()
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
        view = self.plotWidget
        exporter = Exporter(view.getPlotItem())
        with QPainter(surface) as painter:
            if not painter.isActive():
                raise OSError(tr("Could not render the graph."))
            painter.fillRect(QRectF(0, 0, size.width(), size.height()), view.backgroundBrush())
            exporter.setExportMode(True, {"antialias": True, "resolutionScale": scale})
            previous_opacity = self.legend.opacity()
            self.legend.setOpacity(0)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                plot_rect = QRectF(0, 0, source.width() * scale, source.height() * scale)
                view.scene().render(painter, plot_rect, source)
            finally:
                self.legend.setOpacity(previous_opacity)
                exporter.setExportMode(False)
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
        self.render_timer.stop()
        self.legend.set_entries([])
        for series in self.series:
            self.plotWidget.removeItem(series.curve)
        self.series.clear()
        self.times.clear()
        self.start_time = None
        self.cursor_point.clear()
        self.plotWidget.enableAutoRange()
        self.table.clearSpans()
        self.table.setRowCount(0)

        first_row = 0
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
            curve = self.plotWidget.plot(pen=pg.mkPen(color, width=2), symbolBrush=color,
                                         symbolPen=pg.mkPen(color), symbolSize=7, symbol=MARKERS[0][1])
            series = GraphSeries(instrument, number, name, unit, curve)
            self.series.append(series)
            self._add_controls(row, series, color)

        if len(channels) - first_row > 1:
            self.table.setSpan(first_row, 0, len(channels) - first_row, 1)
        self._resize_table_controls()
        self._refresh_legend()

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
        self._center_control(row, 6, marker)

        style = QComboBox()
        bind_text(style, "Linestyle for {label}", "setAccessibleName", label=series.label)
        bind_choices(style, LINE_STYLES)
        style.currentIndexChanged.connect(lambda _: self._set_line_style(series, style.currentData()))
        self._center_control(row, 7, style)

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
        self.plotWidget.viewport().update()

    def _set_curve_marker(self, series, symbol):
        """Apply the chosen marker to the curve."""
        series.curve.setSymbol(symbol)
        self.plotWidget.viewport().update()

    def _set_line_style(self, series, style):
        """Apply the chosen line style while keeping the pen color and width."""
        pen = QPen(series.curve.opts["pen"])
        pen.setStyle(style)
        series.curve.setPen(pen)
        self.plotWidget.viewport().update()

    def _set_curve_visibility(self, series, visible):
        """Update curve visibility and refresh the legend."""
        series.curve.setVisible(visible)
        self.cursor_point.clear()
        self._refresh_legend()

    def _refresh_legend(self):
        """Rebuild legend entries from the currently visible curves."""
        self.legend.set_entries(
            (series.curve, self._legend_label(series))
            for series in self.series if series.curve.isVisible()
        )

    def _legend_label(self, series):
        """Combine the channel label with its scale factor and unit when applicable."""
        details = [series.factor] if self.scale_check.isChecked() else []
        unit = series.unit.strip()
        if unit:
            details.append(unit)
        return f"{series.label} ({', '.join(details)})" if details else series.label

    def _append_sample(self, sample):
        """Queue a sweep and schedule a batched update of visible curves."""
        timestamp, values, *relative = sample
        if not self.series or len(values) != len(self.series):
            return
        time = timestamp if isinstance(timestamp, datetime) else datetime.strptime(timestamp, "%Y/%m/%d %H:%M:%S.%f")
        if self.start_time is None:
            self.start_time = time
        self.times.append(relative[0] * 60 if relative else (time - self.start_time).total_seconds())
        for series, value in zip(self.series, values):
            if isfinite(value):
                series.peak = max(series.peak, abs(value))
            series.values.append(value if isfinite(value) else np.nan)
        if not self.render_timer.isActive():
            self.render_timer.start()

    @staticmethod
    def _normalize(values, exponent):
        # Keep the divisor representable for the smallest subnormal values.
        """Apply the scale exponent without underflowing the divisor."""
        if exponent < -323:
            return values * 1e308 * 1e16
        return values / 10.0 ** exponent

    def _render_curves(self):
        """Update plot samples and refresh any changed scale labels."""
        times = np.asarray(self.times) / self.time_unit.currentData()
        scale_changed = False
        for row, series in enumerate(self.series):
            exponent = floor(log10(series.peak)) if series.peak else 0
            if exponent != series.exponent:
                series.exponent = exponent
                self.table.item(row, 3).setText(series.factor)
                scale_changed = True
            values = np.asarray(series.values)
            series.curve.setData(times, self._normalize(values, exponent) if self.scale_check.isChecked() else values)
        if scale_changed:
            self._refresh_legend()

    def eventFilter(self, watched, event):
        """Clear the point tooltip and marker when the pointer leaves the plot viewport."""
        if event.type() == QEvent.Type.Leave and watched is self.plotWidget.viewport():
            self.point_tooltip.hide()
            self.cursor_point.clear()
        return super().eventFilter(watched, event)

    def hideEvent(self, event):
        """Dismiss the point tooltip when hiding the graph tab."""
        self.point_tooltip.hide()
        super().hideEvent(event)

    def _show_tooltip(self, position):
        """Show the nearest visible reading with graph-language number formatting."""
        view = self.plotWidget.getPlotItem().vb
        if not self.times or not view.sceneBoundingRect().contains(position):
            self.cursor_point.clear()
            self.point_tooltip.hide()
            return
        point = view.mapSceneToView(position)
        seconds_per_unit = self.time_unit.currentData()
        index = int(np.abs(np.asarray(self.times) - point.x() * seconds_per_unit).argmin())
        candidates = [
            (float(self._normalize(series.values[index], series.exponent))
             if self.scale_check.isChecked() else series.values[index], series)
            for series in self.series if series.curve.isVisible() and isfinite(series.values[index])
        ]
        if not candidates:
            self.cursor_point.clear()
            self.point_tooltip.hide()
            return
        normalized, series = min(candidates, key=lambda candidate: abs(candidate[0] - point.y()))
        time = self.times[index] / seconds_per_unit
        value = series.values[index]
        self.cursor_point.setData([time], [normalized])
        unit = self.time_unit.currentText()
        shown_time = display_decimal(f"{time:.4g}", self.decimal_separator)
        shown_value = display_decimal(f"{value:.6g}", self.decimal_separator)
        reading = f"{shown_time} {unit} · {shown_value} {series.unit}".rstrip()
        self.point_tooltip.show_reading(QCursor.pos(), series.label, reading)

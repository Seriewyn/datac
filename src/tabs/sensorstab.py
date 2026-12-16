from __future__ import annotations

import csv
import math
from io import StringIO

from PySide6.QtCore import QEvent, QRect, QSettings, QSignalBlocker, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QDoubleValidator, QFont, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QStyle,
    QStyleOption,
    QStyleOptionButton,
    QStyleOptionHeader,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from acquisition.configuration import ChannelSettings, measurement_ranges
from acquisition.scaling import parse_scaling
from instruments.drivers import ChannelSpec, IDN, device_class_for_model
from preferences import decimal_locale, display_decimal, interface_decimal_separator
from tabs.devicetab import DetectedDevice
from tabs.math_text import draw_formula_path, formula_path
from tabs.scaling_preview import scaling_mathtext
from tabs.table_style import is_edit_enter, style_table

from localization import bind_text, tr
from ui.messages import MessageBox
from ui.scaling_dialog import ScalingDialog


COLUMN_LABELS = ("Number", "Name", "Scan", "Function", "Range", "Unit", "Scale", "a", "b", "c", "Custom formula", "Minimum", "Maximum", "Beep", "Email", "Stop")


COLUMN_SIZES = (
    ("Number", 20, 1), ("Channel name", 22, 2), ("Scan", 18, 1),
    ("Resistance (4-wire)", 48, 1), ("Read and reset", 22, 1), ("Unit text", 24, 1),
    ("Scale", 18, 1), ("00000", 22, 1), ("00000", 22, 1), ("00000", 22, 1),
    ("a + b*x + c*x**2", 28, 1), ("00000", 22, 1), ("00000", 22, 1),
    ("Beep", 18, 1), ("Email", 18, 1), ("Stop", 18, 1),
)


def column_widths(metrics):
    """Measure translated sample labels and calculate the base sensor column widths."""
    return [round((max(metrics.horizontalAdvance(tr(label)),
                       metrics.horizontalAdvance(tr(header))) + padding) * multiplier)
            for (label, padding, multiplier), header in zip(COLUMN_SIZES, COLUMN_LABELS)]


ALARM_ACTION_COLUMNS = (13, 14, 15)
ALARM_EMAIL_COLUMN = 14
BOOLEAN_COLUMNS = (2, 6, *ALARM_ACTION_COLUMNS)
FUNCTION_COLUMN = 3
RANGE_COLUMN = 4
UNIT_COLUMN = 5
COEFFICIENT_COLUMNS = range(7, 10)
FORMULA_COLUMN = 10
ALARM_COLUMNS = (11, 12)
NUMERIC_COLUMNS = (*COEFFICIENT_COLUMNS, *ALARM_COLUMNS)
FORMULA_FONT = "stix"
MIN_FORMULA_SCALE = 0.85
MAX_STACKED_FORMULA_DEPTH = 2


def is_modified_tab(event):
    """Identify Tab or Backtab chords reserved by the platform or application."""
    return (
        event.type() == QEvent.Type.KeyPress
        and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
        and bool(event.modifiers() & ~Qt.KeyboardModifier.ShiftModifier)
    )


class ChannelComboBox(QComboBox):
    """Open a sensor dropdown immediately and notify the delegate when it closes."""
    popup_closed = Signal()

    def __init__(self, parent, style):
        """Initialize the dropdown and install the popup event filter."""
        super().__init__(parent)
        self.setStyle(style)
        self.setBackgroundRole(QPalette.ColorRole.Base)
        self.setAutoFillBackground(True)
        self.view().installEventFilter(self)

    def eventFilter(self, watched, event):
        """Report popup dismissal while preserving keyboard navigation rules."""
        if event.type() == QEvent.Type.Hide:
            QTimer.singleShot(0, self, self.popup_closed.emit)
        return super().eventFilter(watched, event)


class ChannelNumberValidator(QDoubleValidator):
    """Accept a keypad decimal point with the locale used by the coefficient editor."""
    def __init__(self, parent, *, allow_empty):
        super().__init__(parent)
        self.allow_empty = allow_empty

    def validate(self, text, position):
        """Normalize the decimal separator before validating the numeric text."""
        if self.allow_empty and not text:
            return self.State.Acceptable, text, position
        return super().validate(display_decimal(text, self.locale().decimalPoint()), position)


class ChannelDelegate(QStyledItemDelegate):
    """Paint grouped headers, centered checkboxes and single-click dropdown cells."""
    def check_rect(self, option):
        """Compute the shared paint and click rectangle for a checkbox."""
        widget = self.parent()
        rect = widget.style().subElementRect(
            QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, widget
        )
        rect.moveCenter(option.rect.center())
        return rect

    @staticmethod
    def formula_button_rect(rect):
        return rect.adjusted(4, 2, -4, -2)

    def paint(self, painter, option, index):
        """Draw grouped headers and specialized cells while preserving table selection colors."""
        widget = self.parent()
        style = widget.style()
        if index.row() < 2:
            header = QStyleOptionHeader()
            header.initFrom(widget.horizontalHeader())
            header.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Horizontal
            header.rect = option.rect
            header.text = index.data() or ""
            header.textAlignment = Qt.AlignmentFlag.AlignCenter
            header.section = index.column()
            header.position = (
                QStyleOptionHeader.SectionPosition.Beginning if index.column() == 0 else
                QStyleOptionHeader.SectionPosition.End
                if index.column() + widget.columnSpan(index.row(), index.column()) == widget.columnCount()
                else QStyleOptionHeader.SectionPosition.Middle
            )
            painter.save()
            painter.setFont(widget.horizontalHeader().font())
            background = QStyleOptionHeader(header)
            gradient_rect = QRect(header.rect)
            gradient_rect.setTop(widget.rowViewportPosition(0))
            gradient_rect.setHeight(widget.rowHeight(0) + widget.rowHeight(1))
            background.rect = gradient_rect
            painter.setClipRect(header.rect, Qt.ClipOperation.IntersectClip)
            style.drawControl(QStyle.ControlElement.CE_HeaderSection, background, painter, widget.horizontalHeader())
            style.drawControl(QStyle.ControlElement.CE_HeaderLabel, header, painter, widget.horizontalHeader())
            painter.restore()
            return
        if index.column() == FORMULA_COLUMN:
            cell = QStyleOptionViewItem(option)
            self.initStyleOption(cell, index)
            mathtext = (
                scaling_mathtext(cell.text, max_stacked_depth=MAX_STACKED_FORMULA_DEPTH)
                if cell.text else None
            )
            path = formula_path(mathtext, FORMULA_FONT) if mathtext else None
            label = cell.text.replace(" ** ", "^").replace(" * ", " × ") or tr("Undefined")
            cell.text = ""
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, widget)
            button = QStyleOptionButton()
            button.rect = self.formula_button_rect(cell.rect)
            button.palette = cell.palette
            button.state = cell.state & (QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Active)
            content_rect = button.rect.adjusted(6, 2, -6, -2)
            if path is not None:
                reference = formula_path("$x$", FORMULA_FONT)
                scale = cell.fontMetrics.xHeight() / reference.boundingRect().height()
                if path.boundingRect().height() * scale * MIN_FORMULA_SCALE > content_rect.height():
                    path = None
            if path is None:
                # Inline operators keep nested fractions and powers at the text size.
                button.text = cell.fontMetrics.elidedText(
                    label, Qt.TextElideMode.ElideRight, max(0, content_rect.width()),
                )
            style.drawControl(QStyle.ControlElement.CE_PushButton, button, painter, widget)
            if path is not None:
                group = (cell.palette.currentColorGroup()
                         if button.state & QStyle.StateFlag.State_Enabled else QPalette.ColorGroup.Disabled)
                draw_formula_path(painter, path, content_rect,
                                  cell.palette.color(group, QPalette.ColorRole.ButtonText), scale,
                                  elide=True)
            return
        if index.column() in BOOLEAN_COLUMNS:
            cell = QStyleOptionViewItem(option)
            self.initStyleOption(cell, index)
            indicator = QStyleOption(cell)
            indicator.rect = self.check_rect(cell)
            indicator.state &= ~QStyle.StateFlag.State_HasFocus
            indicator.state |= (QStyle.StateFlag.State_On if cell.checkState == Qt.CheckState.Checked
                                else QStyle.StateFlag.State_Off)
            cell.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, widget)
            style.drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck,
                                indicator, painter, widget)
            return

        if index.row() >= 2 and index.column() in (FUNCTION_COLUMN, RANGE_COLUMN):
            cell = QStyleOptionViewItem(option)
            self.initStyleOption(cell, index)
            cell.text = tr(cell.text)
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, widget)
            arrow = QStyleOption(option)
            arrow.rect = QRect(option.rect.right() - 15, option.rect.center().y() - 5, 10, 10)
            style.drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorArrowDown, arrow, painter, widget)
        elif index.column() in NUMERIC_COLUMNS:
            cell = QStyleOptionViewItem(option)
            self.initStyleOption(cell, index)
            cell.text = display_decimal(cell.text, widget.decimal_separator)
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, widget)
        else:
            super().paint(painter, option, index)

    def editorEvent(self, event, model, option, index):
        """Apply unmodified clicks within a checkbox indicator to its stored state."""
        if not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            return False
        if index.row() >= 2 and index.column() in BOOLEAN_COLUMNS and event.type() in (
            QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
        ):
            cell = QStyleOptionViewItem(option)
            self.initStyleOption(cell, index)
            if (event.button() != Qt.MouseButton.LeftButton
                    or event.modifiers() != Qt.KeyboardModifier.NoModifier
                    or not self.check_rect(cell).contains(event.position().toPoint())):
                return False
            if event.type() == QEvent.Type.MouseButtonRelease:
                state = (Qt.CheckState.Unchecked if cell.checkState == Qt.CheckState.Checked
                         else Qt.CheckState.Checked)
                return model.setData(index, state.value, Qt.ItemDataRole.CheckStateRole)
            return event.type() == QEvent.Type.MouseButtonDblClick
        return super().editorEvent(event, model, option, index)

    def eventFilter(self, editor, event):
        """Commit text edits immediately and preserve modified Tab shortcuts."""
        if is_modified_tab(event):
            event.accept()
            return True
        if (isinstance(editor, QLineEdit) and event.type() == QEvent.Type.KeyPress
                and is_edit_enter(event)):
            event.accept()
            if not event.isAutoRepeat() and editor.hasAcceptableInput():
                self.commitData.emit(editor)
                self.closeEditor.emit(editor, QStyledItemDelegate.EndEditHint.SubmitModelCache)
            return True
        return super().eventFilter(editor, event)

    def createEditor(self, parent, option, index):
        """Create a dropdown for measurement choices or a localized coefficient editor."""
        table = self.parent()
        if index.column() in (FUNCTION_COLUMN, RANGE_COLUMN):
            editor = ChannelComboBox(parent, table.style())
            for value in table.choices(index.row(), index.column()):
                editor.addItem(tr(value), value)
            editor.activated.connect(lambda: self.commitData.emit(editor))
            editor.popup_closed.connect(lambda: self.closeEditor.emit(editor))
            QTimer.singleShot(0, editor, editor.showPopup)
            return editor
        editor = super().createEditor(parent, option, index)
        if index.column() in NUMERIC_COLUMNS:
            validator = ChannelNumberValidator(editor, allow_empty=index.column() in ALARM_COLUMNS)
            validator.setLocale(decimal_locale(table.decimal_separator))
            editor.setValidator(validator)
        return editor

    def setEditorData(self, editor, index):
        """Initialize the editor from the canonical value stored in the table."""
        if isinstance(editor, QComboBox):
            editor.setCurrentIndex(editor.findData(index.data()))
        elif index.column() in NUMERIC_COLUMNS:
            editor.setText(display_decimal(index.data() or "", self.parent().decimal_separator))
            editor.selectAll()
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        """Commit the selected choice or coefficient in its canonical form."""
        if isinstance(editor, QComboBox):
            self.parent().set_value(index.row(), index.column(), editor.currentData())
        elif index.column() in NUMERIC_COLUMNS:
            self.parent().set_value(index.row(), index.column(), editor.text().replace(",", "."))
        else:
            super().setModelData(editor, model, index)


class ChannelTable(QTableWidget):
    """Maintain one instrument's sensor rows and implement editing and CSV clipboard actions."""
    def __init__(self, channels):
        """Set up the delegate, selection behavior and acquisition edit state."""
        super().__init__(len(channels) + 2, len(COLUMN_LABELS))
        self.channels = channels
        self.decimal_separator = interface_decimal_separator()
        self.acquisition_active = False
        self.alarm_email_available = False
        style_table(self)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setItemDelegate(ChannelDelegate(self))
        self.clicked.connect(self.open_dropdown)
        self.itemChanged.connect(self._function_changed)

    def open_dropdown(self, index):
        """Open the function or range editor for an eligible click."""
        if (
            not self.acquisition_active
            and index.row() >= 2
            and index.column() in (FUNCTION_COLUMN, RANGE_COLUMN)
            and QApplication.keyboardModifiers() == Qt.KeyboardModifier.NoModifier
        ):
            self.begin_cell_edit(index)

    def open_formula(self, index):
        """Edit the selected formula and switch on scaling when it is saved."""
        if (self.acquisition_active or index.row() < 2 or index.column() != FORMULA_COLUMN
                or not index.flags() & Qt.ItemFlag.ItemIsEnabled):
            return
        row = index.row()
        dialog = ScalingDialog(self.value(row, FORMULA_COLUMN), self)
        if dialog.exec():
            self.set_value(row, FORMULA_COLUMN, dialog.source)
            if dialog.source:
                self.set_value(row, 6, "1")
        dialog.deleteLater()

    def begin_cell_edit(self, index):
        """Start editing an enabled cell when no editor is already open."""
        editable = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable
        if self.state() != QAbstractItemView.State.EditingState and (index.flags() & editable) == editable:
            self.edit(index, QAbstractItemView.EditTrigger.AllEditTriggers, None)

    def set_acquisition_active(self, active):
        """Lock or unlock sensor editing and refresh the disabled appearance."""
        self.acquisition_active = active
        self.refresh_channel_availability()

    def _function_changed(self, item):
        """Refresh reservations when a measurement function changes."""
        if item.row() >= 2 and item.column() == FUNCTION_COLUMN:
            self.refresh_channel_availability()

    def refresh_channel_availability(self):
        """Disable sense channels reserved by configured four-wire measurements."""
        reserved = set()
        for row, spec in enumerate(self.channels, start=2):
            driver = device_class_for_model(spec.instrument_model)
            sense = driver.four_wire_sense_channel(spec, self.value(row, FUNCTION_COLUMN))
            if sense is not None:
                reserved.add(sense)
        with QSignalBlocker(self):
            for row, spec in enumerate(self.channels, start=2):
                is_reserved = spec.number in reserved
                has_formula = bool(self.value(row, FORMULA_COLUMN))
                if is_reserved:
                    self.set_value(row, 2, "0")
                enabled = Qt.ItemFlag.ItemIsEnabled
                for column in range(self.columnCount()):
                    item = self.item(row, column)
                    flags = item.flags()
                    locked = is_reserved or self.acquisition_active or (
                        column == ALARM_EMAIL_COLUMN and not self.alarm_email_available
                    ) or (
                        has_formula and column in COEFFICIENT_COLUMNS
                    )
                    item.setFlags(flags & ~enabled if locked else flags | enabled)
                    if column == ALARM_EMAIL_COLUMN:
                        item.setToolTip("" if self.alarm_email_available else tr(
                            "Set an email address in Settings to use email alarms.",
                        ))

    def _warn_acquisition_active(self):
        """Tell the user how to stop acquisition before editing sensors."""
        MessageBox.information(
            self, tr("Acquisition running"),
            tr("Stop the acquisition in Scan and Data before editing sensors."),
        )

    def mousePressEvent(self, event):
        """Handle dropdown clicks, unavailable email actions and acquisition locks."""
        index = self.indexAt(event.position().toPoint())
        if (index.row() >= 2 and index.column() == ALARM_EMAIL_COLUMN
                and not self.alarm_email_available and not self.acquisition_active
                and event.button() == Qt.MouseButton.LeftButton):
            MessageBox.information(self, tr("Alarm"), tr("Set an email address in Settings to use email alarms."))
            event.accept()
            return
        if index.isValid() and index.row() < 2:
            event.accept()
            return
        if (self.acquisition_active and event.button() == Qt.MouseButton.LeftButton
                and index.row() >= 2 and index.column() > 0):
            self._warn_acquisition_active()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        position = event.position().toPoint()
        index = self.indexAt(position)
        super().mouseReleaseEvent(event)
        if (event.button() == Qt.MouseButton.LeftButton
                and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and index.column() == FORMULA_COLUMN
                and index == self.currentIndex()
                and self.itemDelegate().formula_button_rect(self.visualRect(index)).contains(position)):
            self.open_formula(index)

    def mouseDoubleClickEvent(self, event):
        """Reject double-click editing while acquisition is active."""
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and index.row() < 2:
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def event(self, event):
        """Retain the current cell when Qt receives a modified Tab key."""
        if is_modified_tab(event):
            event.ignore()
            return False
        return super().event(event)

    def choices(self, row, column):
        """Return the functions or ranges available for the specified channel."""
        if column == FUNCTION_COLUMN:
            return self.channels[row - 2].functions or ("",)
        return measurement_ranges(self.value(row, FUNCTION_COLUMN), self.channels[row - 2])

    def default_value(self, row, column, *, function=None):
        """Return the reset value for a channel field."""
        if column == FUNCTION_COLUMN:
            return self.choices(row, column)[0]
        if column == RANGE_COLUMN:
            if function is None:
                function = self.value(row, FUNCTION_COLUMN)
            ranges = measurement_ranges(function, self.channels[row - 2])
            return "Type T" if function == "Thermocouple" and "Type T" in ranges else ranges[0]
        if column == UNIT_COLUMN:
            return device_class_for_model(self.channels[row - 2].instrument_model).DEFAULT_UNIT
        if column in BOOLEAN_COLUMNS or column in COEFFICIENT_COLUMNS:
            return "0"
        return ""

    def value(self, row, column):
        """Return the stored text or the checkbox state encoded as zero or one."""
        item = self.item(row, column)
        if column == FORMULA_COLUMN:
            return item.data(Qt.ItemDataRole.UserRole) or ""
        if column in BOOLEAN_COLUMNS:
            return "1" if item.checkState() == Qt.CheckState.Checked else "0"
        return item.text()

    def set_value(self, row, column, value):
        """Update one field and reset the range when its function changes."""
        item = self.item(row, column)
        if column == FORMULA_COLUMN:
            expression = parse_scaling(value)[0] if value else ""
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setText(expression)
            item.setToolTip(expression)
            if not self.signalsBlocked():
                self.refresh_channel_availability()
        elif column in BOOLEAN_COLUMNS:
            item.setCheckState(Qt.CheckState.Checked if value == "1" else Qt.CheckState.Unchecked)
        elif item.text() != value:
            item.setText(value)
            if column == FUNCTION_COLUMN:
                self.set_value(row, RANGE_COLUMN, self.default_value(row, RANGE_COLUMN))

    def keyPressEvent(self, event):
        """Handle editing shortcuts, CSV clipboard actions and navigation."""
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if self.acquisition_active and (
            event.matches(QKeySequence.StandardKey.Paste)
            or event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace, Qt.Key.Key_F2,
                               Qt.Key.Key_Space)
            or enter
            or (event.text().isprintable() and not event.modifiers() &
                (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
        ):
            self._warn_acquisition_active()
            return
        if is_edit_enter(event):
            if not event.isAutoRepeat():
                checkboxes = [item for item in self.selectedItems()
                              if item.flags() & Qt.ItemFlag.ItemIsUserCheckable
                              and item.flags() & Qt.ItemFlag.ItemIsEnabled]
                if checkboxes:
                    for item in checkboxes:
                        item.setCheckState(Qt.CheckState.Checked)
                elif self.currentColumn() == FORMULA_COLUMN:
                    self.open_formula(self.currentIndex())
                else:
                    self.begin_cell_edit(self.currentIndex())
            event.accept()
            return
        cells = sorted((index.row(), index.column()) for index in self.selectedIndexes())
        if event.matches(QKeySequence.StandardKey.Copy) and cells:
            self.copy_cells(cells)
        elif event.matches(QKeySequence.StandardKey.Paste) and cells:
            try:
                self.paste_cells(*cells[0])
            except (csv.Error, ValueError) as exc:
                MessageBox.warning(self, tr("Cannot paste CSV"), str(exc))
        elif event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and cells:
            for row, column in cells:
                if column and self.item(row, column).flags() & Qt.ItemFlag.ItemIsEnabled:
                    self.set_value(row, column, self.default_value(row, column))
        else:
            super().keyPressEvent(event)

    @staticmethod
    def csv_separator():
        """Return the configured clipboard delimiter."""
        return QSettings("DATAC", "DATAC").value("clipboard/csv_separator", ";", type=str)

    def copy_cells(self, cells):
        """Copy the selected rectangle as CSV using the displayed decimal separator."""
        selected = set(cells)
        first_row, last_row = cells[0][0], cells[-1][0]
        first_column = min(column for _, column in cells)
        last_column = max(column for _, column in cells)
        output = StringIO(newline="")
        writer = csv.writer(output, delimiter=self.csv_separator())
        for row in range(first_row, last_row + 1):
            values = []
            for column in range(first_column, last_column + 1):
                value = self.value(row, column) if (row, column) in selected else ""
                if column in NUMERIC_COLUMNS:
                    value = display_decimal(value, self.decimal_separator)
                values.append(value)
            writer.writerow(values)
        QApplication.clipboard().setText(output.getvalue())

    def paste_cells(self, first_row, first_column):
        """Validate the pasted rectangle before changing any channel settings."""
        source = StringIO(QApplication.clipboard().text(), newline="")
        rows = csv.reader(source, delimiter=self.csv_separator(), strict=True)
        updates = []
        visible_columns = self.columnCount() - sum(self.isColumnHidden(column) for column in (*ALARM_COLUMNS, *ALARM_ACTION_COLUMNS))
        locale = decimal_locale(".")
        for row, values in enumerate(rows, start=first_row):
            if row >= self.rowCount() or first_column + len(values) > visible_columns:
                raise ValueError(tr("The CSV selection does not fit in the table."))
            function = self.value(row, FUNCTION_COLUMN)
            for column, value in enumerate(values or [""], start=first_column):
                if column == 0 or not self.item(row, column).flags() & Qt.ItemFlag.ItemIsEnabled:
                    continue
                if not value:
                    value = self.default_value(row, column, function=function)
                choices = None
                if column == FUNCTION_COLUMN:
                    choices = self.choices(row, column)
                elif column == RANGE_COLUMN:
                    choices = measurement_ranges(function, self.channels[row - 2])
                elif column in BOOLEAN_COLUMNS:
                    choices = ("0", "1")
                if choices is not None and value not in choices:
                    value = next((choice for choice in choices if tr(choice) == value), value)
                if choices is not None and value not in choices:
                    channel = self.channels[row - 2].number
                    raise ValueError(
                        tr('Invalid {column} value "{value}" on channel {channel}.',
                           column=tr(COLUMN_LABELS[column]), value=value, channel=channel)
                    )
                if column == FUNCTION_COLUMN:
                    function = value
                if column in NUMERIC_COLUMNS and value:
                    value = value.replace(",", ".")
                    number, valid = locale.toDouble(value)
                    if not valid or not math.isfinite(number):
                        message = ('Invalid alarm threshold "{value}".' if column in ALARM_COLUMNS
                                   else 'Invalid numeric coefficient "{value}".')
                        raise ValueError(tr(message, value=value))
                if column == FORMULA_COLUMN and value:
                    parse_scaling(value)
                updates.append((row, column, value))
        for row, column, value in updates:
            if self.item(row, column).flags() & Qt.ItemFlag.ItemIsEnabled:
                self.set_value(row, column, value)


class InstrumentChannels(QWidget):
    """Present one instrument alias and its collapsible sensor table."""
    def __init__(self, device: DetectedDevice, default_name: str, parent=None):
        """Build the instrument heading, channel rows and module status labels."""
        super().__init__(parent)
        self.default_name = default_name
        self.saved_name = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QWidget()
        heading = QHBoxLayout(header)
        heading.setContentsMargins(0, 0, 0, 0)

        self.toggle = QToolButton()
        bind_text(self.toggle, "Expand or collapse instrument channels", "setAccessibleName")
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        heading.addWidget(self.toggle)

        self.name_edit = QLineEdit()
        bind_text(self.name_edit, "Instrument name", "setAccessibleName")
        self.name_edit.setPlaceholderText(default_name)
        self.name_edit.setMaximumWidth(220)
        self.name_edit.installEventFilter(self)
        heading.addWidget(self.name_edit)

        model = "Agilent 34970A" if device.model.casefold() == "34970a" else device.model
        identity = QLabel(f"({model} · {device.resource_name})")
        identity.setTextFormat(Qt.TextFormat.PlainText)
        identity.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        heading.addWidget(identity)
        layout.addWidget(header, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.contents = QWidget()
        contents_layout = QVBoxLayout(self.contents)
        contents_layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.contents)

        if device.channel_error:
            contents_layout.addWidget(bind_text(QLabel(), "Could not read the instrument's channels."))
        elif device.unread_slots:
            slots = ", ".join(str(slot // 100) for slot in device.unread_slots)
            contents_layout.addWidget(bind_text(QLabel(), "Could not read modules in slots {slots}.", slots=slots))
        elif not device.channels:
            contents_layout.addWidget(bind_text(QLabel(), "No scannable channels detected."))

        self.table = ChannelTable(device.channels)
        if device.channels:
            self._configure_table(device.channels)
            contents_layout.addWidget(self.table, alignment=Qt.AlignmentFlag.AlignHCenter)
        else:
            self.table.setParent(self.contents)
            self.table.hide()

        self.toggle.toggled.connect(self._set_expanded)
        self._set_expanded(True)

    def set_acquisition_active(self, active):
        """Lock both the channel settings and the instrument alias during acquisition."""
        self.table.set_acquisition_active(active)
        self.name_edit.setReadOnly(active)
        self._update_name_palette()

    def changeEvent(self, event):
        """Recolor the alias field after palette changes."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "name_edit"):
            self._update_name_palette()

    def _update_name_palette(self):
        """Match the alias editor colors to its edit state and current theme."""
        if not self.name_edit.isReadOnly():
            self.name_edit.setPalette(QPalette())
            return
        palette = self.palette()
        palette.setBrush(QPalette.ColorRole.Base, palette.button())
        palette.setBrush(QPalette.ColorRole.Text, palette.placeholderText())
        self.name_edit.setPalette(palette)

    def eventFilter(self, watched, event):
        """Warn when the user tries to edit a locked instrument alias."""
        if watched is self.name_edit and self.name_edit.isReadOnly():
            mouse_click = (
                event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            )
            edit_key = event.type() == QEvent.Type.KeyPress and (
                event.matches(QKeySequence.StandardKey.Paste)
                or event.matches(QKeySequence.StandardKey.Cut)
                or event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete, Qt.Key.Key_F2)
                or (event.text().isprintable() and not event.modifiers() &
                    (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
            )
            if mouse_click or edit_key:
                self.table._warn_acquisition_active()
                return True
        return super().eventFilter(watched, event)

    @Slot(bool)
    def _set_expanded(self, expanded: bool) -> None:
        """Show or hide the instrument table and update its disclosure arrow."""
        self.contents.setVisible(expanded)
        self.toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )

    HEADER_GROUPS = (
        (0, 3, "Channel"), (3, 3, "Measurement"), (6, 5, "Scaling (a+bx+cx²)"), (11, 5, "Alarm"),
    )

    def set_alarms_enabled(self, enabled, email_available):
        self.table.alarm_email_available = email_available
        self.table.refresh_channel_availability()
        for column in (*ALARM_COLUMNS, *ALARM_ACTION_COLUMNS):
            self.table.setColumnHidden(column, not enabled)
        if self.table.channels:
            self._resize_table_columns()

    def retranslate(self):
        """Refresh the existing grouped headers and column widths."""
        table = self.table
        if table.item(0, 0) is None:
            return
        for column, _, label in self.HEADER_GROUPS:
            table.item(0, column).setText(tr(label))
        for column, label in enumerate(COLUMN_LABELS):
            table.item(1, column).setText(tr(label))
        table.setHorizontalHeaderLabels((tr("Channel number"), *(tr(label) for label in COLUMN_LABELS[1:])))
        row_height = max(28, table.fontMetrics().height() + 10)
        table.verticalHeader().setDefaultSectionSize(row_height)
        table.setFixedHeight(row_height * table.rowCount() + 2 * table.frameWidth())
        self._resize_table_columns()
        table.viewport().update()

    def resizeEvent(self, event):
        """Recompute table widths when the instrument section grows or shrinks."""
        super().resizeEvent(event)
        if self.table.channels:
            self._resize_table_columns()

    def _resize_table_columns(self):
        """Distribute extra width between the channel name and function columns."""
        table = self.table
        header = table.horizontalHeader()
        widths = [max(width, header.minimumSectionSize()) for width in column_widths(table.fontMetrics())]
        frame = 2 * table.frameWidth()
        visible_width = sum(width for column, width in enumerate(widths) if not table.isColumnHidden(column))
        extra = min(240, max(0, self.contentsRect().width() - visible_width - frame) // 3)
        widths[1] += extra // 2
        widths[FUNCTION_COLUMN] += extra - extra // 2
        for column, width in enumerate(widths):
            header.resizeSection(column, width)
        table.setFixedWidth(sum(width for column, width in enumerate(widths)
                                if not table.isColumnHidden(column)) + frame)

    def _configure_table(self, channels: tuple[ChannelSpec, ...]) -> None:
        """Build the grouped header rows and insert the hardware channels."""
        table = self.table
        table.horizontalHeader().hide()
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setSizeAdjustPolicy(QTableWidget.SizeAdjustPolicy.AdjustIgnored)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        for column, width, label in self.HEADER_GROUPS:
            table.setSpan(0, column, 1, width)
            self._set_label(0, column, tr(label), header=True)
        for column, label in enumerate(COLUMN_LABELS):
            self._set_label(1, column, tr(label), header=True)
        self.retranslate()

        with QSignalBlocker(table):
            for row, channel in enumerate(channels, start=2):
                self._add_channel(row, channel)
        table.refresh_channel_availability()

    def _set_label(self, row: int, column: int, text: str, *,
                   header: bool = False) -> QTableWidgetItem:
        """Create a centered item with the flags and font appropriate to its row."""
        item = QTableWidgetItem(text)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if header:
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            font = item.font()
            font.setWeight(QFont.Weight.DemiBold)
            item.setFont(font)
        self.table.setItem(row, column, item)
        return item

    def _add_channel(self, row: int, channel: ChannelSpec) -> None:
        """Initialize one channel row using the driver's available choices."""
        item = self._set_label(row, 0, str(channel.number))
        item.setToolTip(channel.module)
        for column in range(1, len(COLUMN_LABELS)):
            if column in BOOLEAN_COLUMNS:
                item = self._set_label(row, column, "")
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
            elif column == FORMULA_COLUMN:
                self._set_label(row, column, "")
            else:
                item = self._set_label(row, column, self.table.default_value(row, column))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)

    def channel_settings(self) -> list[ChannelSettings]:
        """Read the editable channel configuration from the sensor rows."""
        settings = []
        for row, spec in enumerate(self.table.channels, start=2):
            name, scan, function, measure_range, unit, scale, a, b, c, formula, minimum, maximum, beep, email, stop = (
                self.table.value(row, column) for column in range(1, len(COLUMN_LABELS))
            )
            settings.append(ChannelSettings(
                spec, name, scan == "1", function, measure_range, unit, scale == "1", (a, b, c), formula, minimum, maximum, beep == "1", email == "1", stop == "1",
            ))
        return settings

    def apply_channel_settings(self, settings: list[ChannelSettings]) -> None:
        """Apply saved settings to matching channel numbers and supported choices."""
        rows = {spec.number: row for row, spec in enumerate(self.table.channels, start=2)}
        with QSignalBlocker(self.table):
            for ch in settings:
                row = rows.get(ch.spec.number)
                if row is None:
                    continue
                self.table.set_value(row, 1, ch.name)
                self.table.set_value(row, 2, str(int(ch.scan)))
                if ch.function in self.table.choices(row, FUNCTION_COLUMN):
                    self.table.set_value(row, FUNCTION_COLUMN, ch.function)
                    if ch.measurement_range in self.table.choices(row, RANGE_COLUMN):
                        self.table.set_value(row, RANGE_COLUMN, ch.measurement_range)
                self.table.set_value(row, 5, ch.unit)
                self.table.set_value(row, 6, str(int(ch.scale)))
                for column, value in zip(COEFFICIENT_COLUMNS, ch.coefficients):
                    self.table.set_value(row, column, value)
                self.table.set_value(row, FORMULA_COLUMN, ch.custom_formula)
                for column, limit in zip(ALARM_COLUMNS, (ch.alarm_minimum, ch.alarm_maximum)):
                    self.table.set_value(row, column, limit)
                actions = (ch.alarm_beep, ch.alarm_email, ch.alarm_stop)
                for column, action in zip(ALARM_ACTION_COLUMNS, actions):
                    self.table.set_value(row, column, str(int(action)))
        self.table.refresh_channel_availability()


class SensorsTab(QWidget):
    """Coordinate the sections for the selected instruments."""
    configuration_changed = Signal()

    def __init__(self, parent=None):
        """Create the scrollable instrument area and its initial placeholder."""
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll)

        content = QWidget()
        self.scroll.setWidget(content)
        self.sections = QVBoxLayout(content)
        self.empty = bind_text(QLabel(), "Select instruments in Device Setup to configure their channels.")
        self.sections.addWidget(self.empty, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.sections.addStretch()
        self.instrument_sections: dict[str, InstrumentChannels] = {}
        self.alarms_enabled = False
        self.alarm_email_available = False

    def set_alarms_enabled(self, enabled, email_available=False):
        self.alarms_enabled = enabled
        self.alarm_email_available = email_available
        for section in self.instrument_sections.values():
            section.set_alarms_enabled(enabled, email_available)

    def retranslate(self):
        """Refresh table labels in all existing instrument sections."""
        for section in self.instrument_sections.values():
            section.retranslate()

    def update_decimal_format(self):
        """Repaint coefficients using the current interface separator."""
        separator = interface_decimal_separator()
        for section in self.instrument_sections.values():
            section.table.decimal_separator = separator
            section.table.viewport().update()

    def set_acquisition_active(self, active):
        """Apply the acquisition edit lock to every instrument section."""
        for section in self.instrument_sections.values():
            section.set_acquisition_active(active)

    def minimum_table_width(self) -> int:
        """Calculate the width needed for all sensor columns and surrounding margins."""
        table = QTableWidget(0, len(COLUMN_LABELS), self)
        header = table.horizontalHeader()
        columns_width = sum(max(width, header.minimumSectionSize())
                            for column, width in enumerate(column_widths(table.fontMetrics()))
                            if self.alarms_enabled or column not in (*ALARM_COLUMNS, *ALARM_ACTION_COLUMNS))
        scroll_bar = self.scroll.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        outer = self.layout().contentsMargins()
        inner = self.sections.contentsMargins()
        width = (columns_width + 2 * table.frameWidth() + 2 * self.scroll.frameWidth()
                 + scroll_bar + outer.left() + outer.right()
                 + inner.left() + inner.right())
        table.deleteLater()
        return width

    @Slot(list)
    def set_devices(self, devices: list[DetectedDevice]) -> None:
        """Reconcile instrument sections with the new selection and assign default aliases."""
        active = {device.resource_name for device in devices}
        for resource in self.instrument_sections.keys() - active:
            section = self.instrument_sections.pop(resource)
            self.sections.removeWidget(section)
            section.hide()
            section.deleteLater()

        names = {name.casefold() for section in self.instrument_sections.values()
                 for name in (section.default_name, section.saved_name) if name}
        for device in devices:
            if device.resource_name not in self.instrument_sections:
                identity = IDN.parse(device.idn)
                base = identity.serial.strip() if identity.serial_number else device.resource_name
                if base.casefold() in names:
                    base = f"{base} · {device.resource_name}"
                default_name = base
                suffix = 2
                while default_name.casefold() in names:
                    default_name = f"{base} ({suffix})"
                    suffix += 1
                names.add(default_name.casefold())
                section = InstrumentChannels(device, default_name)
                section.set_alarms_enabled(self.alarms_enabled, self.alarm_email_available)
                section.name_edit.editingFinished.connect(lambda section=section: self._commit_name(section))
                section.table.itemChanged.connect(lambda _: self.configuration_changed.emit())
                self.instrument_sections[device.resource_name] = section
                self.sections.insertWidget(self.sections.count() - 1, section)
        self.empty.setVisible(not devices)

    def _commit_name(self, section):
        """Keep instrument names unique when an edit is committed."""
        name = section.name_edit.text().strip()
        display_name = name or section.default_name
        other_names = {(other.saved_name or other.default_name).casefold()
                       for other in self.instrument_sections.values() if other is not section}
        if display_name.casefold() in other_names:
            section.name_edit.setText(section.saved_name)
            MessageBox.warning(self, tr("Instrument name"), tr(
                "Instrument name already used: {name}. Choose unique instrument names.", name=display_name,
            ))
        else:
            section.saved_name = name
            self.configuration_changed.emit()

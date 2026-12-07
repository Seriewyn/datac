"""Qt controls and measurement table for the acquisition session."""

from datetime import datetime
from importlib.util import find_spec
from math import isfinite, isnan
import os
from pathlib import Path
import sys
from time import monotonic

import numpy as np
from PySide6.QtCore import QEvent, QSettings, QSize, QThreadPool, Qt, QTimer, Signal
from PySide6.QtGui import QFontInfo
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDoubleSpinBox, QGridLayout, QHeaderView,
    QLabel, QTableWidget, QTableWidgetItem, QToolButton,
    QHBoxLayout, QVBoxLayout, QWidget,
)

from acquisition.alarm_email import AlarmEmailJob, AlarmEmailSettings
from acquisition.files import (
    AcquisitionData, RecordingContinuation, acquisition_columns, acquisition_filename,
    acquisition_snapshot, alarm_code, acquisition_template, instrument_display_name, scanned_channels,
)
from acquisition.worker import ScanWorker
from ui.appearance import action_icon
from ui.file_dialog import confirm_file_replacement
from preferences import (
    ALARM_EMAIL_DELAY_KEY, ALARMS_ENABLED_KEY, EXPORT_ALARMS_KEY, DEFAULT_FONT_SIZE, decimal_locale, dialog_directory, display_decimal, interface_decimal_separator,
)
from tabs.math_text import ChannelNameDelegate
from tabs.table_style import style_table

from localization import bind_choices, bind_text, tr
from ui.messages import MessageBox


class TimingSpinBox(QDoubleSpinBox):
    """Accept the keypad decimal point while displaying the interface locale."""
    def validate(self, text, position):
        """Normalize the decimal point before Qt validates a typed value."""
        return super().validate(display_decimal(text, self.locale().decimalPoint()), position)

    def valueFromText(self, text):
        """Parse the number typed using the timing field’s display locale."""
        return super().valueFromText(display_decimal(text, self.locale().decimalPoint()))


class DataTab(QWidget):
    """Manage acquisition timing, controls and the latest measurements."""
    samples_ready = Signal(object, object, object)
    scan_channels_changed = Signal(list)
    acquisition_active = Signal(bool)
    alarm_display_changed = Signal()
    presence_checked = Signal(dict)
    detected_serial_settings_accepted = Signal(str, object)

    ALARM_COLUMN = 7

    def __init__(self, get_instruments, parent=None, *, simulate=0):
        """Build the timing controls and read-only measurement table."""
        super().__init__(parent)
        self.get_instruments = get_instruments
        self.simulate = simulate
        self.is_port_present = lambda port: True
        self.scan_rows = []
        self.extrema = {}
        self.alarms_enabled = False
        self.alarm_channels = {}
        self.active_alarms = {}
        self.last_alarm = None
        self.last_alarm_email_at = float("-inf")
        self.alarm_email_job = None
        self.alarm_email_failed = False
        self.acquisition = None
        self.worker = None
        self.restart_requested = False
        self.serial_dialog = None
        self.readings_timer = QTimer(self, interval=100, singleShot=True)
        self.readings_timer.timeout.connect(self._refresh_readings_table)

        page = QHBoxLayout(self)
        page.addStretch(1)
        content = QWidget()
        content.setMaximumWidth(1280)
        layout = QVBoxLayout(content)
        page.addWidget(content, stretch=20)
        page.addStretch(1)
        timing = QWidget()
        settings = QGridLayout(timing)
        settings.setContentsMargins(0, 0, 0, 0)
        self.start = self._add_timing_row(
            settings, 0, "Start", ("Immediately", "Manual"), 0,
        )
        self.end = self._add_timing_row(
            settings, 1, "End", ("Never", "Manual"), 0.001,
        )
        self.interval = self._add_timing_row(
            settings, 2, "Scan interval", ("Fastest", "Manual"), 0.001,
        )

        settings.setColumnMinimumWidth(4, 70)
        controls = QHBoxLayout()
        controls.setSpacing(24)
        self.play_button = QToolButton()
        bind_text(self.play_button, "Start acquisition", "setToolTip")
        self.play_button.clicked.connect(self._start_acquisition)
        self.stop_button = QToolButton()
        bind_text(self.stop_button, "Stop acquisition", "setAccessibleName")
        bind_text(self.stop_button, "Stop acquisition", "setToolTip")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_acquisition)
        for button in (self.play_button, self.stop_button):
            controls.addWidget(button)
        self._resize_control_buttons()
        self._set_play_icon("play")
        self.stop_button.setIcon(action_icon(self.palette(), "stop", self.stop_button.iconSize().width()))
        settings.addLayout(controls, 0, 5, 3, 1)
        layout.addWidget(timing, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.alarm_notice = QLabel()
        self.alarm_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.alarm_notice.setWordWrap(True)
        self.alarm_notice.hide()
        layout.addWidget(self.alarm_notice)

        self.table = QTableWidget(0, self.ALARM_COLUMN + 1)
        self.table.setColumnHidden(self.ALARM_COLUMN, True)
        style_table(self.table)
        self.table.setItemDelegateForColumn(2, ChannelNameDelegate(self.table))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(0, 260)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.retranslate()
        layout.addWidget(self.table)
        self.update_decimal_format()

    def retranslate(self):
        """Refresh acquisition headers, timing labels and function names."""
        headers = ("Instrument", "Channel number", "Channel name", "Function", "Value", "Minimum", "Maximum", "Alarm")
        self.table.setHorizontalHeaderLabels([tr(header) for header in headers])
        self._resize_channel_number_column()
        for mode, value, unit in (self.start, self.end, self.interval):
            title = tr(mode.property("timingTitle"))
            value.setAccessibleName(tr("{field} value", field=title))
            unit.setAccessibleName(tr("{field} unit", field=title))
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 3)
            item.setText(tr(item.data(Qt.ItemDataRole.UserRole)))
        self._refresh_alarms()

    def _resize_channel_number_column(self):
        """Keep the channel number heading readable in the current language and font."""
        header = self.table.horizontalHeader()
        label = self.table.horizontalHeaderItem(1).text()
        header.resizeSection(1, max(175, header.fontMetrics().horizontalAdvance(label) + 32))

    def update_decimal_format(self):
        """Refresh timing locales and reformat the current values and extrema."""
        self.decimal_separator = interface_decimal_separator()
        locale = decimal_locale(self.decimal_separator)
        for _, value, _ in (self.start, self.end, self.interval):
            value.setLocale(locale)
        if self.acquisition is not None and self.acquisition.samples:
            self._display_values(self.acquisition.samples[-1].values)

    def _set_play_icon(self, symbol):
        """Set the current Play or Pause icon and its accessible name."""
        self._play_symbol = symbol
        self.play_button.setIcon(action_icon(self.palette(), symbol, self.play_button.iconSize().width()))
        bind_text(self.play_button, "Pause acquisition" if symbol == "pause" else "Start acquisition",
                  "setAccessibleName")

    def _resize_control_buttons(self):
        """Scale the controls and icons with the interface font."""
        scale = QFontInfo(self.font()).pixelSize() / DEFAULT_FONT_SIZE
        icon_size = round(18 * scale)
        for button in (self.play_button, self.stop_button):
            button.setFixedSize(round(42 * scale), round(36 * scale))
            button.setIconSize(QSize(icon_size, icon_size))

    def changeEvent(self, event):
        """Refresh acquisition controls when the font or palette changes."""
        super().changeEvent(event)
        if (event.type() in (QEvent.Type.FontChange, QEvent.Type.PaletteChange)
                and hasattr(self, "_play_symbol")):
            if event.type() == QEvent.Type.FontChange:
                self._resize_control_buttons()
                if hasattr(self, "table"):
                    self._resize_channel_number_column()
            for button, symbol in ((self.play_button, self._play_symbol), (self.stop_button, "stop")):
                button.setIcon(action_icon(self.palette(), symbol, button.iconSize().width()))

    @staticmethod
    def _add_timing_row(layout, row, title, choices, minimum):
        """Create a mode selector with optional duration and unit fields."""
        mode = QComboBox()
        bind_choices(mode, ((choice, choice) for choice in choices))
        value = TimingSpinBox()
        value.setDecimals(3)
        value.setRange(minimum, 999_999)
        value.setValue(1)
        unit = QComboBox()
        for label, seconds in (("s", 1), ("min", 60), ("h", 3600), ("d", 86400)):
            unit.addItem(label, seconds)
        value.setEnabled(False)
        unit.setEnabled(False)
        mode.currentIndexChanged.connect(lambda index: value.setEnabled(index == 1))
        mode.currentIndexChanged.connect(lambda index: unit.setEnabled(index == 1))

        label = bind_text(QLabel(), title)
        mode.setProperty("timingTitle", title)
        label.setBuddy(mode)
        value.setAccessibleName(tr("{field} value", field=tr(title)))
        unit.setAccessibleName(tr("{field} unit", field=tr(title)))
        for column, widget in enumerate((label, mode, value, unit)):
            layout.addWidget(widget, row, column)
        return mode, value, unit

    @staticmethod
    def _seconds(fields):
        """Convert the manual timing value to seconds or return zero for the automatic mode."""
        mode, value, unit = fields
        return value.value() * unit.currentData() if mode.currentIndex() == 1 else 0

    def showEvent(self, event):
        """Refresh Play availability when visiting the acquisition tab."""
        super().showEvent(event)
        self._refresh_readings_table()
        if self.worker is None:
            self.update_play_availability()

    def update_play_availability(self):
        """Allow Play to explain an empty scan and block scans without a present instrument."""
        instruments = self.get_instruments()
        has_checked_channel = any(channel.scan for item in instruments for channel in item.channels)
        has_present_instrument = any(self.is_port_present(item.port) for item in instruments)
        can_click_play = not has_checked_channel or has_present_instrument
        self.play_button.setEnabled(can_click_play)
        bind_text(
            self.play_button, "Start acquisition" if can_click_play
            else "Reconnect an instrument and click Detect in Device Setup", "setToolTip",
        )

    def _initialize_table(self, instruments):
        """Add checked channels to the table and send their metadata to the graph."""
        self.readings_timer.stop()
        self.scan_rows = []
        self.extrema.clear()
        self.alarm_channels.clear()
        self.active_alarms.clear()
        self.last_alarm = None
        graph_channels = []
        self.table.clearSpans()
        self.table.setRowCount(0)
        for instrument in instruments:
            name = instrument_display_name(instrument)
            first_row = self.table.rowCount()
            for channel in scanned_channels(instrument):
                row = self.table.rowCount()
                self.table.insertRow(row)
                values = (
                    name if row == first_row else "",
                    str(channel.spec.number), channel.name, tr(channel.function), "", "", "", "",
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if column == 3:
                        item.setData(Qt.ItemDataRole.UserRole, channel.function)
                    self.table.setItem(row, column, item)
                self.scan_rows.append((row, channel.unit))
                if channel.alarm_minimum or channel.alarm_maximum:
                    self.alarm_channels[row] = (name, channel, *channel.alarm_limits())
                graph_channels.append((instrument.port, name, channel.spec.number, channel.name, channel.unit))
            row_count = self.table.rowCount() - first_row
            if row_count > 1:
                self.table.setSpan(first_row, 0, row_count, 1)
        self._refresh_alarms()
        self.scan_channels_changed.emit(graph_channels)

    def load_acquisition(self, acquisition):
        """Restore saved samples into the acquisition table and graph."""
        self.acquisition = acquisition if acquisition.columns is not None else None
        self._initialize_table(acquisition.instruments if self.acquisition is not None else [])
        if self.acquisition is not None:
            for start in range(0, len(acquisition.samples), 4096):
                self._process_samples(acquisition.samples[start:start + 4096])
            self._refresh_readings_table()
            self._refresh_alarms()

    def _start_acquisition(self):
        """Start a new run, toggle pause or queue a restart while the worker is stopping."""
        if self.worker is not None:
            if self.worker.cancelled.is_set():
                self.restart_requested = True
                self.play_button.setEnabled(False)
                bind_text(self.play_button, "Acquisition will start once the current scan stops", "setToolTip")
                return
            showing_pause = not self.worker.paused
            self.worker.set_paused(showing_pause)
            self._set_play_icon("play" if showing_pause else "pause")
            bind_text(self.play_button, "Resume acquisition" if showing_pause else "Pause acquisition", "setToolTip")
            return

        instruments = sorted(
            self.get_instruments(), key=lambda instrument: (instrument.model.casefold(), instrument.port),
        )
        if not any(channel.scan for instrument in instruments for channel in instrument.channels):
            MessageBox.warning(
                self, tr("No channels selected"),
                tr("In the Sensors tab, check Scan for at least one channel before starting an acquisition."),
            )
            return
        try:
            for instrument in instruments:
                for channel in instrument.channels:
                    channel.alarm_limits()
        except ValueError as exc:
            MessageBox.warning(self, tr("Acquisition failed"), str(exc))
            return
        settings = QSettings("DATAC", "DATAC")
        for instrument in instruments:
            instrument.name = instrument_display_name(instrument)
        export_alarms = self.alarms_enabled and settings.value(EXPORT_ALARMS_KEY, False, type=bool)
        self.alarm_email_config = AlarmEmailSettings.load(settings)
        self.alarm_email_delay = settings.value(ALARM_EMAIL_DELAY_KEY, 30, type=int) * 60
        continuation = RecordingContinuation.from_acquisition(self.acquisition)
        if continuation and continuation.export_alarms != export_alarms:
            continuation = None
        acquisition = acquisition_snapshot(instruments, self.acquisition) if continuation else None
        if acquisition is None or acquisition.columns is None:
            continuation = None
        if continuation:
            path = self.acquisition.source
            answer = MessageBox.question(
                self, tr("Continue acquisition?"),
                tr("The sensor settings have not changed. Continue recording in {path}?",
                   path=path) + "\n\n" + tr("Choose No to start a new acquisition file."),
                MessageBox.StandardButton.Yes | MessageBox.StandardButton.No | MessageBox.StandardButton.Cancel,
                MessageBox.StandardButton.Cancel,
            )
            if answer not in (MessageBox.StandardButton.Yes, MessageBox.StandardButton.No):
                return
            if answer != MessageBox.StandardButton.Yes:
                continuation = None
        file_format = (path.suffix.casefold()[1:] if continuation
                       else settings.value("acquisition/format", "csv", type=str))
        if file_format == "xlsx" and find_spec("openpyxl") is None:
            MessageBox.warning(self, tr("Acquisition failed"),
                                tr("XLSX recording requires openpyxl. Install it or select CSV in Settings."))
            return
        replace_existing = False
        if not continuation:
            directory = settings.value("acquisition/directory", "", type=str)
            folder = Path(os.path.expanduser(directory)) if directory else dialog_directory(
                settings, "acquisition/directory",
            )
            try:
                template = acquisition_template(settings)
                path = folder / acquisition_filename(template, file_format, datetime.now())
                if path.is_dir():
                    raise ValueError(tr("The acquisition filename points to a directory."))
            except ValueError as exc:
                MessageBox.warning(self, tr("Acquisition failed"), str(exc))
                return
            # Declining continuation always leaves the previous acquisition file intact.
            if self.acquisition is not None and self.acquisition.source is not None:
                previous = self.acquisition.source.resolve()
                if path.resolve() == previous:
                    suffix = 2
                    initial = path
                    while True:
                        path = initial.with_name(f"{initial.stem}-{suffix}{initial.suffix}")
                        if not path.exists() and not path.is_symlink():
                            break
                        suffix += 1
            replace_existing = path.exists() or path.is_symlink()
            if replace_existing and not confirm_file_replacement(self, path):
                return
            acquisition = AcquisitionData(instruments, columns=acquisition_columns(instruments),
                                          export_alarms=export_alarms)
            self.acquisition = acquisition
            self._initialize_table(instruments)
        worker = ScanWorker(
            acquisition, self._seconds(self.start), self._seconds(self.interval),
            self._seconds(self.end) or float("inf"), path,
            replace_existing, self,
            simulate=self.simulate, continuation=continuation, alarms_enabled=self.alarms_enabled,
        )
        worker.readings_ready.connect(self._show_readings)
        worker.recording_completed.connect(self._recording_completed)
        worker.failed.connect(self._show_error)
        worker.recording_failed.connect(self._show_recording_error)
        worker.presence_checked.connect(self.presence_checked)
        worker.serial_choice_requested.connect(self._ask_serial_settings)
        worker.detected_serial_settings_accepted.connect(self.detected_serial_settings_accepted)
        worker.finished.connect(self._acquisition_finished)
        self.worker = worker
        self._set_timing_controls_enabled(False)
        self._set_play_icon("pause")
        bind_text(self.play_button, "Pause acquisition", "setToolTip")
        self.stop_button.setEnabled(True)
        self.acquisition_active.emit(True)
        worker.start()

    def _set_timing_controls_enabled(self, enabled):
        """Lock timing fields during acquisition and restore manual field availability afterward."""
        for mode, value, unit in (self.start, self.end, self.interval):
            mode.setEnabled(enabled)
            manual = enabled and mode.currentIndex() == 1
            value.setEnabled(manual)
            unit.setEnabled(manual)

    def stop_acquisition(self):
        """Cancel the worker and immediately restore the stopped controls."""
        self.restart_requested = False
        if self.worker is None:
            return
        already_cancelled = self.worker.cancelled.is_set()
        self.worker.cancel()
        if self.serial_dialog is not None:
            self.serial_dialog.reject()
        self._set_play_icon("play")
        bind_text(self.play_button, "Start once the current scan stops", "setToolTip")
        self.play_button.setEnabled(bool(self.scan_rows))
        self.stop_button.setEnabled(False)
        if not already_cancelled:
            self.acquisition_active.emit(False)

    def _acquisition_finished(self):
        """Release the finished worker and process any queued restart."""
        cancelled = self.worker.cancelled.is_set()
        self.worker.deleteLater()
        self.worker = None
        settings = QSettings("DATAC", "DATAC")
        self.set_alarms_enabled(settings.value(ALARMS_ENABLED_KEY, False, type=bool))
        self.readings_timer.stop()
        self._refresh_readings_table()
        self._set_timing_controls_enabled(True)
        self._set_play_icon("play")
        bind_text(self.play_button, "Start acquisition", "setToolTip")
        self.play_button.setEnabled(bool(self.scan_rows))
        self.stop_button.setEnabled(False)
        if not cancelled:
            self.acquisition_active.emit(False)
        if self.restart_requested:
            self.restart_requested = False
            self._start_acquisition()
        else:
            self.update_play_availability()

    def _ask_serial_settings(self, instrument, saved, detected, differences, failure):
        """Ask whether to use the detected serial settings, retry or cancel the scan."""
        worker = self.worker
        if worker is None or worker.cancelled.is_set():
            return
        message = "\n\n".join((
            tr("{instrument} did not respond with the saved settings.", instrument=instrument),
            tr("Saved: {value}", value=saved) + "\n" + tr("Detected: {value}", value=detected),
            tr("Detected → saved:") + "\n" + differences,
            tr("Use the detected settings and update Device Setup, or change the settings "
               "on the instrument's front panel and retry with the saved settings."),
        ))
        dialog = MessageBox(MessageBox.Icon.Warning, tr("RS-232 settings differ"), message, parent=self)
        dialog.setDetailedText(failure)
        use_detected = dialog.addButton(tr("Use detected settings"), MessageBox.ButtonRole.AcceptRole)
        retry = dialog.addButton(tr("Retry saved settings"), MessageBox.ButtonRole.ActionRole)
        retry.setProperty("retryAction", True)
        dialog.addButton(MessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(MessageBox.StandardButton.Cancel)
        self.serial_dialog = dialog

        def finish_choice():
            """Send the recovery dialog result to the active worker."""
            clicked = dialog.clickedButton()
            choice = "detected" if clicked == use_detected else "saved" if clicked == retry else "cancel"
            self.serial_dialog = None
            worker.choose_serial_settings(choice)
            dialog.deleteLater()

        dialog.finished.connect(finish_choice)
        dialog.open()

    def _show_error(self, message):
        """Display an acquisition failure in a themed dialog."""
        if self.worker is None or self.worker.cancelled.is_set():
            return
        self._show_recording_error(message)

    def _show_recording_error(self, message):
        """Display a write failure and return the acquisition to a stopped state."""
        if not self.window().isVisible():
            print(message, file=sys.stderr)
            return
        dialog = MessageBox(MessageBox.Icon.Critical, tr("Acquisition failed"), message, parent=self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def _recording_completed(self, filename):
        """Record the final source path and the number of published samples."""
        xlsx = Path(filename).suffix.casefold() == ".xlsx"
        continuation = self.worker.continuation
        time_unit = continuation.seconds_per_unit if continuation else (60 if xlsx else 1)
        self.acquisition.set_source(filename, seconds_per_unit=time_unit)

    def _show_readings(self):
        """Store every sweep while coalescing table refreshes."""
        if self.worker is None:
            return
        samples = self.worker.take_readings()
        if not samples:
            return
        self.acquisition.samples.extend(samples)
        if self.worker.path.suffix.casefold() == ".csv":
            self._recording_completed(str(self.worker.path))
        for start in range(0, len(samples), 4096):
            self._process_samples(samples[start:start + 4096], notify=True)
        if self.alarms_enabled and self.alarm_channels:
            self._refresh_alarms()
        if self.isVisible() and not self.readings_timer.isActive():
            self.readings_timer.start()

    def _process_samples(self, samples, *, notify=False):
        values = np.asarray([sample.values for sample in samples], dtype=float)
        self._update_extrema(values)
        codes = None
        if self.alarms_enabled and self.alarm_channels:
            codes = []
            for sample in samples:
                self._evaluate_alarms(sample, notify=notify)
                codes.append(self._graph_alarm_codes(sample))
        self.samples_ready.emit(samples, values, codes)

    def _graph_alarm_codes(self, sample):
        if not self.alarms_enabled or not self.alarm_channels:
            return None
        if sample.alarm_codes is not None:
            return sample.alarm_codes
        codes = [0] * len(sample.values)
        for row, (_, _, minimum, maximum) in self.alarm_channels.items():
            codes[row] = alarm_code(sample.values[row], minimum, maximum)
        return codes

    def set_alarms_enabled(self, enabled):
        if self.worker is not None or self.alarms_enabled == enabled:
            return
        self.alarms_enabled = enabled
        self.table.setColumnHidden(self.ALARM_COLUMN, not enabled)
        self.active_alarms.clear()
        self.last_alarm = None
        if enabled and self.acquisition is not None and self.acquisition.samples:
            self._evaluate_alarms(self.acquisition.samples[-1])
        self._refresh_alarms()
        self.alarm_display_changed.emit()

    def _evaluate_alarms(self, sample, *, notify=False):
        """Check already-scaled readings and remember new threshold violations."""
        for row, (instrument, channel, minimum, maximum) in self.alarm_channels.items():
            value = sample.values[row]
            if not isfinite(value):
                continue
            code = sample.alarm_codes[row] if sample.alarm_codes is not None else alarm_code(value, minimum, maximum)
            status = (None, "Below minimum", "Above maximum")[code]
            if status is None:
                self.active_alarms.pop(row, None)
            elif self.active_alarms.get(row) != status:
                self.active_alarms[row] = status
                self.last_alarm = (row, status, value, sample.timestamp)
                if notify:
                    if channel.alarm_beep:
                        QApplication.beep()
                    if channel.alarm_email:
                        self._send_alarm_email(instrument, channel, status, value, sample.timestamp)

    def _send_alarm_email(self, instrument, channel, status, value, timestamp):
        config = self.alarm_email_config
        now = monotonic()
        if not config.recipient or not config.host:
            self.alarm_email_failed = True
            return
        if self.alarm_email_job is not None or now - self.last_alarm_email_at < self.alarm_email_delay:
            return
        self.last_alarm_email_at = now
        reading = display_decimal(f"{value:g}", interface_decimal_separator())
        body = tr(
            "{time} · {instrument} / {channel} · {status} ({reading})",
            time=timestamp.isoformat(sep=" ", timespec="seconds"), instrument=instrument,
            channel=channel.name or str(channel.spec.number), status=tr(status),
            reading=f"{reading} {channel.unit}".rstrip(),
        )
        self.alarm_email_job = AlarmEmailJob(config, tr("Datac alarm"), body)
        self.alarm_email_job.result.finished.connect(self._alarm_email_finished)
        QThreadPool.globalInstance().start(self.alarm_email_job)

    def _alarm_email_finished(self, success):
        self.alarm_email_job = None
        self.alarm_email_failed = not success
        self._refresh_alarms()

    def _refresh_alarms(self):
        if not self.alarms_enabled:
            self.alarm_notice.hide()
            return
        for row in self.alarm_channels:
            status = self.active_alarms.get(row)
            self.table.item(row, self.ALARM_COLUMN).setText(tr(status) if status else "")
        self.alarm_notice.setVisible(self.last_alarm is not None)
        if self.last_alarm is not None:
            row, status, value, timestamp = self.last_alarm
            instrument, channel, _, _ = self.alarm_channels[row]
            channel_name = channel.name or str(channel.spec.number)
            reading = display_decimal(f"{value:g}", interface_decimal_separator())
            message = tr(
                "Last alarm at {time} · {instrument} / {channel} · {status} ({reading})",
                time=timestamp.strftime("%H:%M:%S"), instrument=instrument, channel=channel_name,
                status=tr(status), reading=f"{reading} {channel.unit}".rstrip(),
            )
            if self.alarm_email_failed:
                message += "\n" + tr("Email could not be sent. Check the SMTP settings.")
            self.alarm_notice.setText(message)

    def _refresh_readings_table(self):
        if self.isVisible() and self.acquisition is not None and self.acquisition.samples:
            self._display_values(self.acquisition.samples[-1].values)

    def _update_extrema(self, values):
        """Update each channel's extrema, skipping missing readings."""
        minima = np.fmin.reduce(values, axis=0)
        maxima = np.fmax.reduce(values, axis=0)
        for (row, _), low, high in zip(self.scan_rows, minima, maxima):
            if isnan(low):
                continue
            minimum, maximum = self.extrema.get(row, (low, high))
            self.extrema[row] = min(minimum, low), max(maximum, high)

    def _display_values(self, values):
        """Format the readings using the interface decimal separator and channel units."""
        for (row, unit), value in zip(self.scan_rows, values):
            for column, reading in enumerate((value, *self.extrema.get(row, ())), start=4):
                text = display_decimal(f"{reading:g}", self.decimal_separator)
                self.table.item(row, column).setText(f"{text} {unit}".rstrip())

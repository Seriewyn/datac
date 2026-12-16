"""Qt controls and measurement table for the acquisition session."""

from dataclasses import replace
from datetime import datetime
from heapq import merge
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
    QAbstractItemView, QApplication, QComboBox, QGridLayout, QHeaderView,
    QLabel, QTableWidget, QTableWidgetItem, QToolButton,
    QHBoxLayout, QVBoxLayout, QWidget,
)

from acquisition.alarm_email import AlarmEmailJob, AlarmEmailSettings
from acquisition.files import (
    CHANNEL_TIMESTAMPS_KEY, LAST_ACQUISITION_KEY, AcquisitionData, AcquisitionSample, RecordingContinuation,
    acquisition_columns, acquisition_filename,
    acquisition_parts, acquisition_snapshot, alarm_code, acquisition_template, instrument_display_name,
    last_completed_recording, multi_acquisition_paths, remember_completed_acquisition,
    scanned_channels, validate_instrument_names,
)
from acquisition.worker import ScanWorker
from ui.appearance import action_icon
from ui.file_dialog import confirm_file_replacement
from ui.timing_spin_box import TimingSpinBox
from preferences import (
    ALARM_EMAIL_DELAY_KEY, ALARMS_ENABLED_KEY, EXPORT_ALARMS_KEY, DEFAULT_FONT_SIZE, decimal_locale, dialog_directory, display_decimal, interface_decimal_separator,
)
from tabs.math_text import ChannelNameDelegate
from tabs.table_style import style_table

from localization import TIME_UNITS, bind_choices, bind_text, tr
from ui.messages import MessageBox


class DataTab(QWidget):
    """Manage acquisition timing, controls and the latest measurements."""
    samples_ready = Signal(object, object, object)
    scan_channels_changed = Signal(list)
    acquisition_active = Signal(bool)
    alarm_display_changed = Signal()
    presence_checked = Signal(dict)
    detected_serial_settings_accepted = Signal(str, object)

    ALARM_COLUMN = 8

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
        self.workers = {}
        self.completed_recordings = []
        self.control_port = None
        self.restart_requests = set()
        self.recordings = {}
        self.loaded_recordings = {}
        self.acquisition_folder = None
        self.session_timestamp = None
        self.timeline_start = None
        self.table_instruments = []
        self.instrument_buttons = {}
        self.channel_slices = {}
        self.graph_ports = None
        self.graph_channel_indices = []
        self.graph_channel_slices = {}
        self.latest_values = []
        self.serial_dialogs = {}
        self.readings_timer = QTimer(self, interval=100, singleShot=True)
        self.readings_timer.timeout.connect(self._refresh_readings_table)

        page = QHBoxLayout(self)
        page.addStretch(1)
        content = QWidget()
        content.setMaximumWidth(1280)
        layout = QVBoxLayout(content)
        page.addWidget(content, stretch=40)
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
        self.play_button.clicked.connect(lambda: self._start_acquisition())
        self.stop_button = QToolButton()
        bind_text(self.stop_button, "Stop acquisition", "setAccessibleName")
        bind_text(self.stop_button, "Stop acquisition", "setToolTip")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self._stop_from_controls())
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
        self.table.setItemDelegateForColumn(3, ChannelNameDelegate(self.table))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for column in (0, 1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(1, 115)
        self.retranslate()
        layout.addWidget(self.table)
        self.update_decimal_format()

    def retranslate(self):
        """Refresh acquisition headers, timing labels and function names."""
        headers = ("Ctrl", "Instrument", "Channel number", "Channel name", "Function", "Value", "Minimum", "Maximum", "Alarm")
        self.table.setHorizontalHeaderLabels([tr(header) for header in headers])
        self._resize_channel_columns()
        for mode, value, unit in (self.start, self.end, self.interval):
            title = tr(mode.property("timingTitle"))
            value.setAccessibleName(tr("{field} value", field=title))
            unit.setAccessibleName(tr("{field} unit", field=title))
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 4)
            item.setText(tr(item.data(Qt.ItemDataRole.UserRole)))
        self._refresh_alarms()

    def _resize_channel_columns(self):
        """Keep both channel headings readable in the current language and font."""
        header = self.table.horizontalHeader()
        for column in (0, 2, 3):
            label = self.table.horizontalHeaderItem(column).text()
            header.resizeSection(column, header.fontMetrics().horizontalAdvance(label) + 20)

    def update_decimal_format(self):
        """Refresh timing locales and reformat the current values and extrema."""
        self.decimal_separator = interface_decimal_separator()
        locale = decimal_locale(self.decimal_separator)
        for _, value, _ in (self.start, self.end, self.interval):
            value.setLocale(locale)
        self._display_values(self.latest_values)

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
                    self._resize_channel_columns()
            for button, symbol in ((self.play_button, self._play_symbol), (self.stop_button, "stop")):
                button.setIcon(action_icon(self.palette(), symbol, button.iconSize().width()))
            self.update_play_availability()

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
        bind_choices(unit, TIME_UNITS)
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

    @property
    def worker(self):
        """Return an active worker for callers that only need the running state."""
        return next(iter(self.workers.values()), None)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_configuration()
        self._refresh_readings_table()

    def refresh_configuration(self):
        if not self.workers:
            instruments = self.get_instruments()
            if instruments != self.table_instruments:
                self._rebuild_readings(instruments)
        self.update_play_availability()

    def update_play_availability(self):
        """Update the shared controls and each instrument's independent controls."""
        global_controls = not self.workers or self.control_port is None
        active = [worker for worker in self.workers.values()
                  if global_controls and not worker.cancelled.is_set()]
        running = any(not worker.paused for worker in active)
        self._set_play_icon("pause" if running else "play")
        title = "Pause acquisition" if running else "Resume acquisition" if active else "Start acquisition"
        if self.workers and global_controls and not active:
            title = "Start once the current scan stops"
        bind_text(self.play_button, title, "setToolTip")
        can_start = not self.scan_rows or any(
            self.is_port_present(port) for port, channels in self.channel_slices.items()
            if channels.start < channels.stop
        )
        self.play_button.setEnabled(global_controls and (bool(active) or (can_start and None not in self.restart_requests)))
        self.stop_button.setEnabled(bool(active))
        for instrument in self.table_instruments:
            play, stop = self.instrument_buttons[instrument.port]
            local_controls = not self.workers or self.control_port == instrument.port
            worker = self.workers.get(instrument.port) if local_controls else None
            running = worker is not None and not worker.paused and not worker.cancelled.is_set()
            symbol = "pause" if running else "play"
            play.setIcon(action_icon(self.palette(), symbol))
            stop.setIcon(action_icon(self.palette(), "stop"))
            stopping = worker is not None and worker.cancelled.is_set()
            title = "Pause acquisition" if running else "Resume acquisition" if worker else "Start acquisition"
            if stopping:
                title = "Start once the current scan stops"
            for button, label in ((play, title), (stop, "Stop acquisition")):
                bind_text(button, label, "setToolTip")
                bind_text(button, "{action} · {instrument}", "setAccessibleName",
                          action=tr(label), instrument=instrument_display_name(instrument))
            channels = self.channel_slices[instrument.port]
            can_start = self.is_port_present(instrument.port) and channels.start < channels.stop
            play.setEnabled(local_controls and None not in self.restart_requests and instrument.port not in self.restart_requests
                            and (worker is not None or can_start))
            stop.setEnabled(worker is not None and not stopping)

    def _initialize_table(self, instruments):
        """Add checked channels to the table and send their metadata to the graph."""
        self.readings_timer.stop()
        self.table_instruments = instruments
        self.scan_rows = []
        self.instrument_buttons.clear()
        self.channel_slices.clear()
        self.latest_values = []
        self.extrema.clear()
        self.alarm_channels.clear()
        self.active_alarms.clear()
        self.last_alarm = None
        graph_channels = []
        self.graph_channel_indices.clear()
        self.graph_channel_slices.clear()
        self.table.clearSpans()
        self.table.setRowCount(0)
        for instrument in instruments:
            name = instrument_display_name(instrument)
            first_row = self.table.rowCount()
            offset = len(self.scan_rows)
            graph_offset = len(graph_channels)
            show_on_graph = self.graph_ports is None or instrument.port in self.graph_ports
            for channel in scanned_channels(instrument) or [None]:
                row = self.table.rowCount()
                self.table.insertRow(row)
                values = (
                    "", name if row == first_row else "",
                    str(channel.spec.number) if channel else "", channel.name if channel else "",
                    tr(channel.function) if channel else "", "", "", "", "",
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if column == 1 and row == first_row:
                        item.setToolTip(name)
                    if column == 4:
                        item.setData(Qt.ItemDataRole.UserRole, channel.function if channel else "")
                    self.table.setItem(row, column, item)
                if channel is None:
                    continue
                index = len(self.scan_rows)
                self.scan_rows.append((row, channel.unit))
                self.latest_values.append(None)
                if channel.alarm_minimum or channel.alarm_maximum:
                    self.alarm_channels[index] = (name, channel, *channel.alarm_limits())
                if show_on_graph:
                    self.graph_channel_indices.append(index)
                    graph_channels.append((instrument.port, name, channel.spec.number, channel.name, channel.unit))
            if show_on_graph:
                self.graph_channel_slices[instrument.port] = slice(graph_offset, len(graph_channels))
            self.channel_slices[instrument.port] = slice(offset, len(self.scan_rows))
            controls = QWidget()
            layout = QVBoxLayout(controls)
            layout.setContentsMargins(0, 2, 0, 2)
            layout.setSpacing(0)
            play, stop = QToolButton(), QToolButton()
            play.clicked.connect(lambda checked=False, port=instrument.port: self._start_acquisition(port))
            stop.clicked.connect(lambda checked=False, port=instrument.port: self._stop_from_controls(port))
            layout.addStretch()
            for button in (play, stop):
                layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
            layout.addStretch()
            row_count = self.table.rowCount() - first_row
            if row_count > 1:
                for column in (0, 1):
                    self.table.setSpan(first_row, column, row_count, 1)
            group_height = sum(self.table.rowHeight(row) for row in range(first_row, first_row + row_count))
            extra = max(0, controls.sizeHint().height() - group_height)
            self.table.setRowHeight(first_row, self.table.rowHeight(first_row) + extra)
            self.table.setCellWidget(first_row, 0, controls)
            self.instrument_buttons[instrument.port] = play, stop
        self._refresh_alarms()
        self.scan_channels_changed.emit(graph_channels)

    def load_acquisition(self, recordings, instruments):
        """Restore the selected files for display and export."""
        self.acquisition_folder = None
        self.session_timestamp = None
        self.graph_ports = None
        self.recordings = {part.instruments[0].port: part
                           for recording in recordings for part in acquisition_parts(recording)}
        self.loaded_recordings = {
            port: replace(recording) for port, recording in self.recordings.items()
            if recording.samples and recording.source is not None
        }
        self.acquisition = recordings[0] if len(recordings) == 1 else None
        self._rebuild_readings(instruments)
        self.update_play_availability()

    def _rebuild_readings(self, instruments, *, started_at=None):
        self._initialize_table(instruments)
        recordings = []
        for instrument in instruments:
            recording = self.recordings.get(instrument.port)
            snapshot = acquisition_snapshot([instrument], recording)
            if snapshot.columns is not None and snapshot.samples:
                recordings.append((instrument.port, recording))
        plotted_starts = (recording.samples[0].timestamp for port, recording in recordings
                          if port in self.graph_channel_slices)
        self.timeline_start = min(plotted_starts, default=started_at or self.session_timestamp)
        streams = (self._table_samples(port, recording.samples) for port, recording in recordings)
        batch = []
        for sample in merge(*streams, key=lambda reading: reading.minutes):
            batch.append(sample)
            if len(batch) == 4096:
                self._process_samples(batch)
                batch.clear()
        if batch:
            self._process_samples(batch)
        self._refresh_readings_table()
        self._refresh_alarms()

    def _table_samples(self, port, samples):
        """Place independent sweeps on the common time axis without inventing readings."""
        if len(self.table_instruments) == 1:
            yield from samples
            return
        if self.timeline_start is None:
            self.timeline_start = samples[0].timestamp
        channels = self.channel_slices[port]
        for sample in samples:
            # Infinity marks an unsampled channel. NaN remains an actual missing reading.
            values = [float("inf")] * len(self.scan_rows)
            values[channels] = [value if isfinite(value) else float("nan") for value in sample.values]
            codes = None
            if sample.alarm_codes is not None:
                codes = [0] * len(self.scan_rows)
                codes[channels] = sample.alarm_codes
            elapsed = (sample.timestamp - self.timeline_start).total_seconds() / 60
            offsets = None
            if sample.channel_offsets is not None:
                offsets = [0.0] * len(self.scan_rows)
                offsets[channels] = sample.channel_offsets
            yield AcquisitionSample(sample.timestamp, elapsed, values, codes, sample.after_pause, offsets)

    def resume_loaded_acquisition(self, port=None):
        """Append measurements to the explicitly selected loaded recordings."""
        if not self.workers:
            self._start_acquisition(port, resume_loaded=True)

    def _start_acquisition(self, port=None, *, resume_loaded=False):
        """Toggle the chosen workers, or prepare and start new recordings."""
        if self.workers and port != self.control_port:
            return
        if port is None and self.workers:
            active = [worker for worker in self.workers.values() if not worker.cancelled.is_set()]
            if active:
                pause = any(not worker.paused for worker in active)
                for worker in active:
                    worker.set_paused(pause)
            else:
                self.restart_requests = {None}
            self.update_play_availability()
            return
        if port in self.workers:
            worker = self.workers[port]
            if worker.cancelled.is_set():
                self.restart_requests.add(port)
            else:
                worker.set_paused(not worker.paused)
            self.update_play_availability()
            return

        instruments = self.get_instruments()
        loaded_ports = set(self.loaded_recordings)
        if port is not None:
            loaded_ports &= {port}
        targets = [instrument for instrument in instruments
                   if (port is None or port == instrument.port) and scanned_channels(instrument)
                   and (not resume_loaded or instrument.port in loaded_ports)]
        if resume_loaded and (not loaded_ports or {instrument.port for instrument in targets} != loaded_ports):
            MessageBox.warning(self, tr("Continue acquisition?"), tr(
                "The loaded files can only be continued if every selected file still exists "
                "and its sensor settings match.",
            ))
            return
        if not targets:
            MessageBox.warning(
                self, tr("No channels selected"),
                tr("In the Sensors tab, check Scan for at least one channel before starting an acquisition."),
            )
            return

        settings = QSettings("DATAC", "DATAC")
        export_alarms = self.alarms_enabled and settings.value(EXPORT_ALARMS_KEY, False, type=bool)
        self.alarm_email_config = AlarmEmailSettings.load(settings)
        self.alarm_email_delay = settings.value(ALARM_EMAIL_DELAY_KEY, 30, type=int) * 60
        file_format = settings.value("acquisition/format", "csv", type=str)
        channel_timestamps = settings.value(CHANNEL_TIMESTAMPS_KEY, False, type=bool)
        last_acquisition = settings.value(LAST_ACQUISITION_KEY, {})
        if not isinstance(last_acquisition, dict) or any(
            instrument.port not in last_acquisition for instrument in targets
        ):
            last_acquisition = {}
        multiple = len(instruments) > 1
        pending = []
        try:
            validate_instrument_names(instruments)
            for instrument in targets:
                instrument = replace(instrument, name=instrument_display_name(instrument))
                for channel in instrument.channels:
                    channel.alarm_limits()
                if resume_loaded:
                    previous = self.loaded_recordings[instrument.port]
                else:
                    previous = last_completed_recording(
                        last_acquisition.get(instrument.port, ()), self.recordings.get(instrument.port),
                    )
                continuation = RecordingContinuation.from_acquisition(previous)
                acquisition = acquisition_snapshot([instrument], previous)
                if acquisition.columns is None or (not resume_loaded and (
                    acquisition.export_alarms != export_alarms or acquisition.channel_timestamps != channel_timestamps
                )):
                    continuation = None
                pending.append((instrument, previous, acquisition, continuation))

            resumable = [previous.source for _, previous, _, continuation in pending if continuation]
            resume = False
            if len(resumable) == len(pending):
                if len(targets) == 1:
                    message = tr("The sensor settings have not changed. Continue recording in {path}?",
                                 path=resumable[0])
                    new_file_hint = "Choose No to start a new acquisition file."
                else:
                    message = tr(
                        "The sensor settings have not changed for the files below. Continue recording in them?",
                    ) + "\n\n" + "\n".join(map(str, resumable))
                    new_file_hint = "Choose No to start new acquisition files."
                buttons = MessageBox.StandardButton.Yes | MessageBox.StandardButton.Cancel
                if not resume_loaded:
                    buttons |= MessageBox.StandardButton.No
                    message += "\n\n" + tr(new_file_hint)
                answer = MessageBox.question(
                    self, tr("Continue acquisition?"), message, buttons,
                    MessageBox.StandardButton.Cancel,
                )
                if answer not in (MessageBox.StandardButton.Yes, MessageBox.StandardButton.No):
                    return
                resume = answer == MessageBox.StandardButton.Yes and all(
                    RecordingContinuation.from_acquisition(previous) == continuation
                    for _, previous, _, continuation in pending
                )
            if resume_loaded and not resume:
                raise ValueError(tr(
                    "The loaded files can only be continued if every selected file still exists "
                    "and its sensor settings match.",
                ))

            prepared = []
            protected_paths = set()
            for instrument, previous, acquisition, continuation in pending:
                displayed = self.recordings.get(instrument.port)
                for recording in (previous, displayed):
                    if recording is not None and recording.source is not None:
                        protected_paths.add(recording.source)
                if resume and continuation:
                    path = previous.source
                    acquisition = replace(
                        acquisition, delimiter=previous.delimiter, source=path,
                        source_rows=previous.source_rows, source_stamp=previous.source_stamp,
                        source_seconds_per_unit=previous.source_seconds_per_unit,
                    )
                else:
                    path = continuation = None
                    acquisition = AcquisitionData([instrument], columns=acquisition_columns([instrument]),
                                                  export_alarms=export_alarms, channel_timestamps=channel_timestamps)
                prepared.append((instrument.port, acquisition, continuation, path))

            if any((path.suffix.casefold() if path else f".{file_format}") == ".xlsx"
                   for _, _, _, path in prepared) and find_spec("openpyxl") is None:
                raise ValueError(tr("XLSX recording requires openpyxl. Install it or select CSV in Settings."))
            timestamp = datetime.now()
            directory = settings.value("acquisition/directory", "", type=str)
            folder = Path(os.path.expanduser(directory)) if directory else dialog_directory(
                settings, "acquisition/directory",
            )
            new_paths = {}
            if multiple and any(path is None for _, _, _, path in prepared):
                use_session = self.acquisition_folder is not None and port is not None
                session_folder = self.acquisition_folder if use_session else None
                stamp = self.session_timestamp if use_session else timestamp
                new_paths = multi_acquisition_paths(settings, folder, file_format, stamp, instruments,
                                                    folder=session_folder)
                if any(new_paths[key].exists() or new_paths[key].is_symlink()
                       for key, _, _, path in prepared if path is None):
                    stamp = timestamp
                    new_paths = multi_acquisition_paths(settings, folder, file_format, stamp, instruments)
                self.session_timestamp = stamp
                self.acquisition_folder = next(iter(new_paths.values())).parent
            workers = {}
            for key, acquisition, continuation, path in prepared:
                replace_existing = False
                if path is None:
                    if multiple:
                        path = new_paths[key]
                    else:
                        path = folder / acquisition_filename(acquisition_template(settings), file_format, timestamp)
                        if path.is_dir():
                            raise ValueError(tr("The acquisition filename points to a directory."))
                    if multiple or path.absolute() in protected_paths:
                        initial = path
                        suffix = 2
                        while path.exists() or path.is_symlink():
                            path = initial.with_name(f"{initial.stem}-{suffix}{initial.suffix}")
                            suffix += 1
                    replace_existing = path.exists() or path.is_symlink()
                    if replace_existing and not confirm_file_replacement(self, path):
                        return
                worker = ScanWorker(
                    acquisition, self._seconds(self.start), self._seconds(self.interval),
                    self._seconds(self.end) or float("inf"), path, replace_existing, self,
                    simulate=self.simulate, continuation=continuation, alarms_enabled=self.alarms_enabled,
                )
                workers[key] = worker
        except (OSError, ValueError) as exc:
            MessageBox.warning(self, tr("Acquisition failed"), str(exc))
            return

        # A newly started acquisition supersedes the older group, even after an interruption.
        settings.remove(LAST_ACQUISITION_KEY)
        self.control_port = port
        readings_changed = False
        for key, worker in workers.items():
            displayed = self.recordings.get(key)
            displayed_samples = displayed.samples if displayed is not None else None
            new_samples = worker.acquisition.samples
            if displayed_samples is not new_samples and (displayed_samples or new_samples):
                readings_changed = True
                break
        graph_ports = set(workers)
        graph_changed = graph_ports != self.graph_ports
        self.graph_ports = graph_ports
        self.workers.update(workers)
        self.recordings.update((key, worker.acquisition) for key, worker in workers.items())
        self.acquisition = None if multiple else next(iter(workers.values())).acquisition
        if graph_changed or readings_changed or instruments != self.table_instruments:
            self._rebuild_readings(instruments, started_at=timestamp)
        elif self.timeline_start is None:
            self.timeline_start = self.session_timestamp
        for worker in workers.values():
            worker.readings_ready.connect(self._show_readings)
            worker.recording_completed.connect(self._recording_completed)
            worker.failed.connect(self._show_error)
            worker.recording_failed.connect(self._show_recording_error)
            worker.presence_checked.connect(self.presence_checked)
            worker.serial_choice_requested.connect(self._ask_serial_settings)
            worker.detected_serial_settings_accepted.connect(self.detected_serial_settings_accepted)
            worker.finished.connect(self._acquisition_finished)
        self._set_timing_controls_enabled(False)
        self.update_play_availability()
        self.acquisition_active.emit(True)
        for worker in workers.values():
            worker.start()

    def _set_timing_controls_enabled(self, enabled):
        """Lock timing fields during acquisition and restore manual field availability afterward."""
        for mode, value, unit in (self.start, self.end, self.interval):
            mode.setEnabled(enabled)
            manual = enabled and mode.currentIndex() == 1
            value.setEnabled(manual)
            unit.setEnabled(manual)

    def _stop_from_controls(self, port=None):
        if self.workers and port == self.control_port:
            self.stop_acquisition(port)

    def stop_acquisition(self, port=None):
        """Cancel one worker or every worker and wait for file finalization."""
        if port is None:
            self.restart_requests.clear()
        else:
            self.restart_requests.discard(port)
        workers = self.workers.values() if port is None else (self.workers.get(port),)
        for worker in workers:
            if worker is not None:
                worker.cancel()
                dialog = self.serial_dialogs.get(worker)
                if dialog is not None:
                    dialog.reject()
        self.update_play_availability()

    def _acquisition_finished(self):
        worker = self.sender()
        port = worker.acquisition.instruments[0].port
        self._take_readings(worker)
        self.workers.pop(port)
        worker.deleteLater()
        restart = port in self.restart_requests
        self.restart_requests.discard(port)
        if not self.workers:
            self.control_port = None
            settings = QSettings("DATAC", "DATAC")
            remember_completed_acquisition(settings, self.completed_recordings)
            self.completed_recordings.clear()
            self.set_alarms_enabled(settings.value(ALARMS_ENABLED_KEY, False, type=bool))
            self._set_timing_controls_enabled(True)
            self.readings_timer.stop()
            self._refresh_readings_table()
            self.acquisition_active.emit(False)
        self.update_play_availability()
        if not self.workers and None in self.restart_requests:
            self.restart_requests.clear()
            self._start_acquisition()
        elif restart:
            self._start_acquisition(port)

    def _ask_serial_settings(self, instrument, saved, detected, differences, failure):
        """Ask whether to use the detected serial settings, retry or cancel the scan."""
        worker = self.sender()
        if worker.cancelled.is_set():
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
        self.serial_dialogs[worker] = dialog

        def finish_choice():
            """Send the recovery dialog result to the active worker."""
            clicked = dialog.clickedButton()
            choice = "detected" if clicked == use_detected else "saved" if clicked == retry else "cancel"
            self.serial_dialogs.pop(worker, None)
            worker.choose_serial_settings(choice)
            dialog.deleteLater()

        dialog.finished.connect(finish_choice)
        dialog.open()

    def _show_error(self, message):
        """Display an acquisition failure in a themed dialog."""
        if self.sender().cancelled.is_set():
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
        worker = self.sender()
        self._take_readings(worker)
        xlsx = Path(filename).suffix.casefold() == ".xlsx"
        continuation = worker.continuation
        time_unit = continuation.seconds_per_unit if continuation else (60 if xlsx and not worker.acquisition.channel_timestamps else 1)
        worker.acquisition.set_source(filename, seconds_per_unit=time_unit)
        self.completed_recordings.append(replace(worker.acquisition))
        port = worker.acquisition.instruments[0].port
        loaded = self.loaded_recordings.get(port)
        if continuation and loaded is not None and loaded.source == worker.acquisition.source:
            self.loaded_recordings[port] = replace(worker.acquisition)

    def _show_readings(self):
        self._take_readings(self.sender())

    def _take_readings(self, worker):
        samples = worker.take_readings()
        if not samples:
            return
        recording = worker.acquisition
        recording.samples.extend(samples)
        if worker.path.suffix.casefold() == ".csv":
            unit = worker.continuation.seconds_per_unit if worker.continuation else 1
            recording.set_source(worker.path, seconds_per_unit=unit)
        port = recording.instruments[0].port
        for start in range(0, len(samples), 4096):
            batch = list(self._table_samples(port, samples[start:start + 4096]))
            self._process_samples(batch, notify=True)
        if self.alarms_enabled and self.alarm_channels:
            self._refresh_alarms()
        if self.isVisible() and not self.readings_timer.isActive():
            self.readings_timer.start()

    def _process_samples(self, samples, *, notify=False):
        values = np.asarray([sample.values for sample in samples], dtype=float)
        self._update_extrema(np.where(np.isfinite(values), values, np.nan))
        for index, column in enumerate(values.T):
            sampled = np.flatnonzero(column != np.inf)
            if sampled.size:
                self.latest_values[index] = column[sampled[-1]]
        codes = None
        if self.alarms_enabled and self.alarm_channels:
            codes = []
            for sample in samples:
                self._evaluate_alarms(sample, notify=notify)
                codes.append(self._graph_alarm_codes(sample))
        indices = self.graph_channel_indices
        graph_values = values[:, indices]
        present = np.any(graph_values != np.inf, axis=1)
        if present.any():
            graph_samples = [sample for sample, included in zip(samples, present) if included]
            graph_codes = None if codes is None else np.asarray(codes)[present][:, indices]
            self.samples_ready.emit(graph_samples, graph_values[present], graph_codes)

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
        if enabled and self.recordings:
            for port, recording in self.recordings.items():
                if recording.samples and port in self.channel_slices:
                    snapshot = acquisition_snapshot(
                        [item for item in self.table_instruments if item.port == port], recording,
                    )
                    if snapshot.columns is not None:
                        for sample in self._table_samples(port, recording.samples[-1:]):
                            self._evaluate_alarms(sample)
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
            self.table.item(self.scan_rows[row][0], self.ALARM_COLUMN).setText(tr(status) if status else "")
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
        if self.isVisible():
            self._display_values(self.latest_values)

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
            if value is None:
                continue
            for column, reading in enumerate((value, *self.extrema.get(row, ())), start=5):
                text = display_decimal(f"{reading:g}", self.decimal_separator)
                self.table.item(row, column).setText(f"{text} {unit}".rstrip())

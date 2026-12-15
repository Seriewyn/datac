import csv
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import sys
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow, QSizePolicy, QStyleFactory,
)

from acquisition.files import (
    CSV_SEPARATOR, acquisition_filename, acquisition_snapshot, acquisition_template, instrument_display_name,
    migrate_multi_templates, multi_acquisition_paths,
    read_acquisitions, validate_instrument_names, write_acquisition_copy,
)
from ui.appearance import apply_theme
from ui.detachable_tabs import DetachableTabs
from instruments.drivers import IDN, device_class_for_model
from ui.file_dialog import choose_file, confirm_file_replacement, confirm_yes_no
from localization import bind_text, configure_language, current_language, retranslate_widgets, tr
from ui.messages import MessageBox
from ui.settings_dialog import SettingsDialog
from preferences import ALARMS_ENABLED_KEY, EXPORT_ALARMS_KEY, dialog_directory, interface_font_size, remember_dialog_directory
from tabs.devicetab import DeviceTab
from tabs.sensorstab import SensorsTab
from tabs.datatab import DataTab
from tabs.graphtab import GraphTab


APPLICATION_VERSION = "1.1"
LOAD_DIRECTORY = "configuration/last_load_directory"
SAVE_DIRECTORY = "configuration/last_save_directory"
LEGACY_DIRECTORY = "configuration/last_directory"


class MainWindow(QMainWindow):
    """Coordinate the four DATAC tabs, settings, file operations and shutdown."""
    def __init__(self, *, simulate=0, graph_opengl=True, show_fps=False):
        """Create the application layout and connect device, sensor and acquisition signals."""
        super().__init__()
        self.settings = QSettings("DATAC", "DATAC")
        migrate_multi_templates(self.settings)
        configure_language(QApplication.instance(), self.settings.value("interface/language", "en", type=str))
        apply_theme(QApplication.instance(), self.settings.value("interface/theme", "auto", type=str))
        self._apply_interface_font()
        self.setWindowTitle("Datac — Simulation" if simulate else "Datac")
        self.close_after_acquisition = False
        self.pending_configuration = None
        self.pending_acquisition = None
        self.checking_serial_settings = False
        self.close_after_verification = False

        self.tabs = DetachableTabs()
        self.tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setCentralWidget(self.tabs)

        self.device_tab = DeviceTab(self, simulate=simulate)
        self.sensors_tab = SensorsTab(self)
        self.device_tab.selection_changed.connect(self.sensors_tab.set_devices)
        self.device_tab.detection_started.connect(self.on_detection_started)
        self.device_tab.configuration_check_requested.connect(self.recheck_configuration)
        self.device_tab.configuration_checked.connect(self.finish_configuration_check)
        self.device_tab.serial_check_requested.connect(self.check_serial_settings)
        self.data_tab = DataTab(self.configured_instruments, self, simulate=simulate)
        self.data_tab.is_port_present = self.device_tab.is_port_present
        self.device_tab.selection_changed.connect(self.data_tab.refresh_configuration)
        self.configuration_refresh = QTimer(self, singleShot=True)
        self.configuration_refresh.timeout.connect(self.data_tab.refresh_configuration)
        self.sensors_tab.configuration_changed.connect(self.configuration_refresh.start)
        self.data_tab.presence_checked.connect(self.device_tab.set_presence)
        self.data_tab.detected_serial_settings_accepted.connect(self.device_tab.apply_detected_serial_settings)
        self._apply_alarm_preferences()
        self.graph_tab = GraphTab(self.data_tab, use_opengl=graph_opengl, show_fps=show_fps)
        self.data_tab.acquisition_active.connect(self.on_acquisition_active)

        self.tabs.add_page(self.device_tab, "Device Setup")
        self.tabs.add_page(self.sensors_tab, "Sensors")
        self.tabs.add_page(self.data_tab, "Scan and Data")
        self.tabs.add_page(self.graph_tab, "Graph")
        menu_bar = self.menuBar()
        if sys.platform == "win32":
            # Use Qt's text rendering for the menu labels, as for the table headers.
            style = QStyleFactory.create("Fusion")
            style.setParent(menu_bar)
            menu_bar.setStyle(style)
        menu_bar.setFont(QApplication.font())
        file_menu = menu_bar.addMenu(tr("File"))
        bind_text(file_menu, "File", "setTitle")
        save = bind_text(file_menu.addAction("", self.save_acquisition), "Save acquisition file")
        save.setShortcut(QKeySequence.StandardKey.Save)
        self.load_action = bind_text(file_menu.addAction("", self.load_acquisition), "Load acquisition file")
        self.load_action.setShortcut(QKeySequence.StandardKey.Open)
        self.loaded_resume_menu = bind_text(file_menu.addMenu(""), "Continue in loaded files", "setTitle")
        self.loaded_resume_menu.setEnabled(False)
        self.loaded_resume_menu.aboutToShow.connect(self._populate_loaded_resume_menu)
        if sys.platform == "darwin":
            # Qt moves these entries from the File menu into the native application menu.
            for label, callback, role in (
                ("Settings", self.show_settings, QAction.MenuRole.ApplicationSpecificRole),
                ("About", self.show_about, QAction.MenuRole.AboutRole),
            ):
                action = bind_text(QAction(self), label)
                action.setMenuRole(role)
                if label == "Settings":
                    action.setShortcut(QKeySequence.StandardKey.Preferences)
                action.triggered.connect(callback)
                file_menu.addAction(action)
        else:
            bind_text(menu_bar.addAction("", self.show_settings), "Settings")
            bind_text(menu_bar.addAction("", self.show_about), "About")
        self._resize_to_default()

    def show_settings(self) -> None:
        """Apply accepted preferences and refresh the interface."""
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() == dialog.DialogCode.Accepted:
            language = self.settings.value("interface/language", "en", type=str)
            font_changed = self._apply_interface_font()
            if font_changed:
                self.menuBar().setFont(QApplication.font())
            language_changed = language != current_language()
            if language_changed:
                configure_language(QApplication.instance(), language)
            if font_changed or language_changed:
                self._retranslate()
            self.sensors_tab.update_decimal_format()
            self.data_tab.update_decimal_format()
            self._apply_alarm_preferences()
            self.graph_tab.update_graph_language()
            self.graph_tab.update_scale_preference()

    def _apply_alarm_preferences(self):
        enabled = self.settings.value(ALARMS_ENABLED_KEY, False, type=bool)
        email_available = bool(self.settings.value("alarms/email", "", type=str).strip())
        self.sensors_tab.set_alarms_enabled(enabled, email_available)
        self.data_tab.set_alarms_enabled(enabled)

    def _apply_interface_font(self) -> bool:
        """Apply the saved font size before building or refreshing widgets."""
        font = QApplication.font()
        size = interface_font_size(self.settings)
        if font.pixelSize() == size:
            return False
        font.setPixelSize(size)
        QApplication.setFont(font)
        self.setFont(font)
        return True

    def _resize_to_default(self):
        """Use the sensor table's width as an opening size within the available screen."""
        screen = self.screen().availableGeometry().size()
        width = max(800, self.sensors_tab.minimum_table_width() + 12)
        self.resize(min(width, screen.width()), min(850, max(1, screen.height() - 64)))

    def _retranslate(self):
        """Refresh menu actions, tab labels and translated content in place."""
        retranslate_widgets(self)
        self.tabs.retranslate()
        self.device_tab.retranslate()
        self.sensors_tab.retranslate()
        self.data_tab.retranslate()
        self.graph_tab.retranslate()

    def show_about(self) -> None:
        """Display the application version and contributors."""
        MessageBox.about(
            self, tr("About DATAC"),
            f"<h3>DATAC</h3><p>Version {APPLICATION_VERSION}</p>"
            f"<p><strong>{tr('Contributors')}</strong></p>"
            '<p style="margin-left: 16px; margin-top: 0">'
            "Damien THOMAS<br>Elyamin DAHMANA</p>",
        )

    def set_configuration_tabs_enabled(self, enabled: bool) -> None:
        """Enable or disable the tabs that depend on the configuration."""
        for page in (self.sensors_tab, self.data_tab, self.graph_tab):
            self.tabs.set_page_enabled(page, enabled)

    def configured_instruments(self):
        """Build the complete instrument configuration using the current sensor settings."""
        instruments = self.device_tab.instrument_settings()
        for instrument in instruments:
            section = self.sensors_tab.instrument_sections[instrument.port]
            instrument.channels = section.channel_settings()
            instrument.name = section.name_edit.text().strip()
            instrument.default_name = section.default_name
        return instruments

    def on_acquisition_active(self, active: bool) -> None:
        """Lock or unlock device and sensor configuration during acquisition."""
        self.tabs.set_page_enabled(self.device_tab, not active)
        self.sensors_tab.set_acquisition_active(active)
        self.load_action.setEnabled(not active)
        self.loaded_resume_menu.setEnabled(not active and bool(self.data_tab.loaded_recordings))
        if not active and self.close_after_acquisition:
            self._finish_close()

    def _populate_loaded_resume_menu(self):
        menu = self.loaded_resume_menu
        menu.clear()
        recordings = self.data_tab.loaded_recordings
        if len(recordings) > 1:
            menu.addAction(tr("All loaded instruments"), lambda: self.data_tab.resume_loaded_acquisition())
            menu.addSeparator()
        for port, recording in recordings.items():
            action = menu.addAction(instrument_display_name(recording.instruments[0]).replace("&", "&&"))
            action.triggered.connect(lambda checked=False, port=port: self.data_tab.resume_loaded_acquisition(port))

    def closeEvent(self, event):
        """Confirm shutdown when required and let background tasks finish before closing."""
        if self.pending_configuration is not None:
            event.ignore()
            self.close_after_verification = True
            return
        if self.data_tab.worker is not None:
            event.ignore()
            if self.close_after_acquisition:
                return
            if not confirm_yes_no(
                self, tr("Acquisition running"),
                tr("An acquisition is running. Stop it and close Datac?"),
            ):
                return
            self.close_after_acquisition = True
            self.tabs.attach_all()
            if self.data_tab.worker is None:
                event.accept()
            else:
                self.data_tab.stop_acquisition()
                self.hide()
            return
        self.tabs.attach_all()
        super().closeEvent(event)

    def _finish_close(self):
        """Finish closing the window and exit the Qt event loop."""
        self.close()
        QApplication.quit()

    def on_detection_started(self) -> None:
        """End the active acquisition before probing instruments."""
        self.data_tab.stop_acquisition()

    def save_acquisition(self) -> bool:
        """Save the current configuration and any available samples to a chosen file."""
        if not self.device_tab.instrument_settings():
            MessageBox.warning(self, tr("No device selected"), tr("Select at least one instrument."))
            return False

        try:
            instruments = self.configured_instruments()
            validate_instrument_names(instruments)
        except ValueError as exc:
            MessageBox.warning(self, tr("Save failed"), str(exc))
            return False
        if len(instruments) > 1:
            return self._save_multiple_acquisitions()

        filters = {tr("CSV Files (*.csv)"): ".csv", tr("Excel Files (*.xlsx)"): ".xlsx"}
        file_format = self.settings.value("acquisition/format", "csv", type=str)
        ordered_filters = sorted(filters, key=lambda label: filters[label] != f".{file_format}")
        try:
            suggested_name = acquisition_filename(acquisition_template(self.settings), file_format, datetime.now())
        except ValueError as exc:
            MessageBox.warning(self, tr("Save failed"), str(exc))
            return False
        filename, selected = choose_file(
            self, tr("Save acquisition file"),
            dialog_directory(self.settings, SAVE_DIRECTORY, LEGACY_DIRECTORY), ";;".join(ordered_filters),
            save=True, confirm_overwrite=False,
            suggested_name=suggested_name,
        )
        if not filename:
            return False
        path = Path(filename).absolute()
        selected_suffix = filters.get(selected, f".{file_format}")
        if path.name == suggested_name:
            path = path.with_suffix(selected_suffix)
        elif path.suffix.casefold() not in filters.values():
            path = Path(str(path) + selected_suffix)
        worker = self.data_tab.worker
        if worker is not None and worker.path.resolve() == path.resolve():
            MessageBox.warning(self, tr("Save failed"), tr("Choose a different file while the acquisition is recording."))
            return False
        replace_existing = path.exists() or path.is_symlink()
        if replace_existing and not confirm_file_replacement(self, path):
            return False
        # Read the controls after the dialog so any active sensor editor has committed its value.
        instruments = self.configured_instruments()
        if len(instruments) != 1:
            return False
        recorded = self.data_tab.recordings.get(instruments[0].port)
        acquisition = acquisition_snapshot(instruments, recorded)
        acquisition.export_alarms = (self.settings.value(ALARMS_ENABLED_KEY, False, type=bool)
                                     and self.settings.value(EXPORT_ALARMS_KEY, False, type=bool))
        try:
            write_acquisition_copy(path, acquisition, replace_existing)
        except (OSError, ValueError, csv.Error) as exc:
            MessageBox.critical(self, tr("Save failed"), str(exc))
            return False

        if recorded is not None:
            if acquisition.columns is not None and worker is None:
                recorded.export_alarms = acquisition.export_alarms
                recorded.delimiter = CSV_SEPARATOR
                xlsx = path.suffix.casefold() == ".xlsx"
                recorded.set_source(path, seconds_per_unit=60 if xlsx else 1)
                self.data_tab.acquisition = recorded
            elif recorded.source is not None and recorded.source.resolve() == path.resolve():
                recorded.source = None
                recorded.source_rows = 0
                recorded.source_stamp = None
        remember_dialog_directory(self.settings, SAVE_DIRECTORY, path)
        if acquisition.columns is None:
            message = tr("Configuration saved to:\n{filename}", filename=path)
            if recorded is not None and recorded.samples:
                message += "\n\n" + tr("The previous measurements belong to a different configuration.")
        else:
            message = tr("Acquisition file saved to:\n{filename}", filename=path)
        MessageBox.information(self, tr("Saved"), message)
        return True

    def _save_multiple_acquisitions(self):
        directory, _ = choose_file(
            self, tr("Choose folder…"),
            dialog_directory(self.settings, SAVE_DIRECTORY, LEGACY_DIRECTORY), directory=True,
        )
        if not directory:
            return False
        instruments = self.configured_instruments()
        try:
            validate_instrument_names(instruments)
            file_format = self.settings.value("acquisition/format", "csv", type=str)
            paths = multi_acquisition_paths(self.settings, Path(directory), file_format, datetime.now(), instruments)
            export_alarms = (self.settings.value(ALARMS_ENABLED_KEY, False, type=bool)
                             and self.settings.value(EXPORT_ALARMS_KEY, False, type=bool))
            saved_recordings = []
            for instrument in instruments:
                recording = self.data_tab.recordings.get(instrument.port)
                acquisition = acquisition_snapshot([instrument], recording)
                instrument.name = instrument.name or instrument.default_name
                acquisition.export_alarms = export_alarms
                path = paths[instrument.port]
                write_acquisition_copy(path, acquisition, replace_existing=False)
                if acquisition.columns is not None and instrument.port not in self.data_tab.workers:
                    saved_recordings.append((recording, path))
            for recording, path in saved_recordings:
                recording.export_alarms = export_alarms
                recording.delimiter = CSV_SEPARATOR
                recording.set_source(path, seconds_per_unit=60 if file_format == "xlsx" else 1)
        except (OSError, ValueError, csv.Error) as exc:
            MessageBox.critical(self, tr("Save failed"), str(exc))
            return False
        folder = next(iter(paths.values())).parent
        self.settings.setValue(SAVE_DIRECTORY, str(Path(directory).absolute()))
        MessageBox.information(self, tr("Saved"), tr("Acquisition files saved to:\n{folder}", folder=folder))
        return True

    def load_acquisition(self):
        """Read the selected DATAC files and verify their instruments before applying them."""
        if self.data_tab.worker is not None:
            MessageBox.information(self, tr("Acquisition stopping"),
                                    tr("Wait for the acquisition to stop before loading a file."))
            return
        if self.device_tab.is_detecting():
            MessageBox.information(self, tr("Detection running"), tr("Wait for detection to finish before loading."))
            return

        filenames, _ = choose_file(
            self, tr("Load acquisition file"),
            dialog_directory(self.settings, LOAD_DIRECTORY, LEGACY_DIRECTORY),
            tr("Acquisition files (*.csv *.xlsx)"), multiple=True,
        )
        if not filenames:
            return
        try:
            acquisitions = read_acquisitions(filenames)
            instruments = deepcopy([instrument for acquisition in acquisitions for instrument in acquisition.instruments])
            has_channels = any(acquisition.has_channels for acquisition in acquisitions)
            for instrument in instruments:
                if not instrument.name and instrument.default_name:
                    instrument.name = instrument.default_name
            self.device_tab.prepare_configuration(instruments, has_channels)
        except (OSError, ValueError, csv.Error) as exc:
            MessageBox.critical(self, tr("Load failed"), str(exc))
            return

        remember_dialog_directory(self.settings, LOAD_DIRECTORY, filenames[0])
        self.pending_acquisition = acquisitions
        self.check_configuration(instruments, has_channels)

    def recheck_configuration(self):
        """Verify which of the currently configured instruments are still reachable."""
        if self.data_tab.worker is not None:
            MessageBox.information(self, tr("Acquisition stopping"), tr("Wait for the acquisition to stop before detecting instruments."))
            return
        self.check_configuration(self.configured_instruments(), True)

    def check_serial_settings(self, port):
        """Start verification of the selected instrument's RS-232 settings."""
        if self.pending_configuration is not None or self.device_tab.is_detecting():
            return
        if self.data_tab.worker is not None:
            MessageBox.information(self, tr("Acquisition stopping"), tr("Wait for the acquisition to stop before checking settings."))
            return
        instrument = next((item for item in self.device_tab.instrument_settings()
                           if item.port == port), None)
        if instrument is not None:
            self.check_configuration([instrument], False, serial_check=True)

    def check_configuration(self, instruments, has_channels, *, serial_check=False):
        """Disable editing while the device tab checks the saved instruments."""
        self.pending_configuration = (instruments, has_channels)
        self.checking_serial_settings = serial_check
        self.set_configuration_tabs_enabled(False)
        self.load_action.setEnabled(False)
        self.loaded_resume_menu.setEnabled(False)
        self.device_tab.setEnabled(False)
        self.device_tab.check_configuration(instruments, serial_check=serial_check)

    def finish_configuration_check(self, detected, error):
        """Apply the verified configuration and report unavailable devices or serial mismatches."""
        instruments, has_channels = self.pending_configuration
        acquisitions = self.pending_acquisition
        self.pending_acquisition = None
        if self.close_after_verification:
            self.pending_configuration = None
            self.close()
            return
        if self.checking_serial_settings:
            self.checking_serial_settings = False
            self._restore_configuration_controls()
            self._show_serial_check_result(instruments[0], detected, error)
            return

        reserved = {instrument.port for instrument in instruments}
        for instrument in instruments:
            if any(device.resource_name == instrument.port
                   and IDN.parse(device.idn).matches(instrument.model, instrument.idn)
                   for device in detected):
                continue
            if not IDN.parse(instrument.idn).serial_number:
                continue
            matches = [device for device in detected if device.resource_name not in reserved
                       and IDN.parse(device.idn).matches(instrument.model, instrument.idn)]
            if len(matches) == 1:
                port = matches[0].resource_name
                answer = MessageBox.question(
                    self, tr("Instrument found at another address"),
                    tr("Use {model} at {port} in place of {previous}?", model=instrument.model,
                       port=port, previous=instrument.port),
                    MessageBox.StandardButton.Yes | MessageBox.StandardButton.No,
                    MessageBox.StandardButton.No,
                )
                if answer == MessageBox.StandardButton.Yes:
                    instrument.port = port
                    reserved.add(port)

        has_alarms = any(
            channel.alarm_minimum or channel.alarm_maximum or channel.alarm_beep
            or channel.alarm_email or channel.alarm_stop
            for instrument in instruments for channel in instrument.channels
        )
        export_alarms = any(item.export_alarms for item in acquisitions or ())
        if has_alarms or export_alarms:
            self.settings.setValue(ALARMS_ENABLED_KEY, True)
            if any(item.columns is not None for item in acquisitions or ()):
                self.settings.setValue(EXPORT_ALARMS_KEY, export_alarms)
            self._apply_alarm_preferences()
        devices = self.device_tab.prepare_configuration(instruments, has_channels, detected)
        self.device_tab.apply_configuration(devices, detected)
        for instrument in instruments:
            section = self.sensors_tab.instrument_sections[instrument.port]
            section.apply_channel_settings(instrument.channels)
            section.saved_name = instrument.name
            section.name_edit.setText(instrument.name)
        if acquisitions is not None:
            originals = (instrument for acquisition in acquisitions for instrument in acquisition.instruments)
            for original, configured in zip(originals, instruments):
                original.name = configured.name
                if not original.default_name:
                    original.default_name = self.sensors_tab.instrument_sections[configured.port].default_name
                if original.port != configured.port:
                    original.port = configured.port
                    # A different VISA address requires a new recording with updated headers.
                    for acquisition in acquisitions:
                        if any(item is original for item in acquisition.instruments):
                            acquisition.source_stamp = None
            self.data_tab.load_acquisition(acquisitions, self.configured_instruments())
        else:
            self.data_tab.refresh_configuration()
        self._restore_configuration_controls()
        if self.close_after_verification:
            self.close()
            return
        self.data_tab.update_play_availability()
        serial_mismatches = []
        devices_by_port = {device.resource_name: device for device, _ in devices}
        for instrument in self.device_tab.instrument_settings():
            device = devices_by_port.get(instrument.port)
            if device is None or device.serial_settings is None:
                continue
            driver = device_class_for_model(instrument.model)
            saved = driver.serial_settings_from_config(instrument.serial)
            differences = saved.differences_from(device.serial_settings)
            if differences:
                serial_mismatches.append(
                    f"{instrument.model} ({instrument.port})\n" + "\n".join(differences)
                )
        if serial_mismatches:
            MessageBox.warning(
                self, tr("RS-232 settings differ"),
                "\n\n".join((
                    tr("Detected → saved:"), "\n\n".join(serial_mismatches),
                    tr("Set the values on the right on the instrument's front panel, "
                       "then click Check settings in Device Setup."),
                )),
            )
        unavailable = [f"{device.model} ({device.resource_name})"
                       for device, _ in devices if not device.present]
        if error or unavailable:
            message = tr("Reconnect the instruments and click Detect in Device Setup.")
            if unavailable:
                message = tr("Unavailable instruments:") + "\n" + "\n".join(unavailable) + "\n\n" + message
            if error:
                message = f"{error}\n\n{message}"
            MessageBox.warning(self, tr("Instrument verification"), message)

    def _restore_configuration_controls(self):
        """Restore the controls disabled during instrument verification."""
        self.set_configuration_tabs_enabled(True)
        self.load_action.setEnabled(True)
        self.loaded_resume_menu.setEnabled(bool(self.data_tab.loaded_recordings))
        self.device_tab.setEnabled(True)
        self.pending_configuration = None

    def _show_serial_check_result(self, instrument, detected, error):
        """Update the selected instrument's presence and report serial settings that differ."""
        driver = device_class_for_model(instrument.model)
        saved = driver.serial_settings_from_config(instrument.serial)
        device = next((item for item in detected if item.resource_name == instrument.port
                       and IDN.parse(item.idn).matches(instrument.model, instrument.idn)), None)
        settings = device.serial_settings if device is not None else None
        self.device_tab.set_presence({instrument.port: settings is not None})
        self.device_tab.set_detected_serial_settings(instrument.port, settings)
        self.data_tab.update_play_availability()

        title = f"{instrument.model} ({instrument.port})"
        if settings == saved:
            return
        if settings is not None:
            differences = "\n".join(saved.differences_from(settings))
            message = "\n\n".join((
                tr("{instrument} answered with different settings.", instrument=title),
                tr("Detected → selected:") + "\n" + differences,
                tr("To use the selected settings, set the values on the right "
                   "on the instrument's front panel, then retry."),
            ))
        else:
            message = "\n\n".join((
                tr("Could not verify the configured instrument at {port}.", port=instrument.port),
                tr("Selected settings: {settings}", settings=saved.describe()),
                tr("Check the connection and match the selected settings on the front panel."),
            ))
        dialog = MessageBox(MessageBox.Icon.Warning, tr("Check RS-232 settings"), message, parent=self)
        if error:
            dialog.setDetailedText(error)
        dialog.setStandardButtons(MessageBox.StandardButton.Retry | MessageBox.StandardButton.Close)
        dialog.setDefaultButton(MessageBox.StandardButton.Close)
        if dialog.exec() == MessageBox.StandardButton.Retry:
            self.check_serial_settings(instrument.port)

import csv
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import sys
from PySide6.QtCore import QSettings
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow, QStyleFactory,
)

from acquisition.files import (
    acquisition_filename, acquisition_snapshot, acquisition_template, read_acquisition, write_acquisition_copy,
)
from ui.appearance import apply_theme
from ui.detachable_tabs import DetachableTabs
from instruments.drivers import IDN, device_class_for_model
from ui.file_dialog import choose_file, confirm_file_replacement, confirm_yes_no
from localization import bind_text, configure_language, current_language, retranslate_widgets, tr
from ui.messages import MessageBox
from ui.settings_dialog import SettingsDialog
from preferences import dialog_directory, interface_font_size, remember_dialog_directory
from tabs.devicetab import DeviceTab
from tabs.sensorstab import SensorsTab
from tabs.datatab import DataTab
from tabs.graphtab import GraphTab


APPLICATION_VERSION = "1.0"
LOAD_DIRECTORY = "configuration/last_load_directory"
SAVE_DIRECTORY = "configuration/last_save_directory"
LEGACY_DIRECTORY = "configuration/last_directory"


class MainWindow(QMainWindow):
    """Coordinate the four DATAC tabs, settings, file operations and shutdown."""
    def __init__(self):
        """Create the application layout and connect device, sensor and acquisition signals."""
        super().__init__()
        self.settings = QSettings("DATAC", "DATAC")
        configure_language(QApplication.instance(), self.settings.value("interface/language", "en", type=str))
        apply_theme(QApplication.instance(), self.settings.value("interface/theme", "auto", type=str))
        self._apply_interface_font()
        self.setWindowTitle("Datac")
        self.close_after_acquisition = False
        self.pending_configuration = None
        self.pending_acquisition = None
        self.checking_serial_settings = False
        self.close_after_verification = False

        self.tabs = DetachableTabs()
        self.setCentralWidget(self.tabs)

        self.device_tab = DeviceTab(self)
        self.sensors_tab = SensorsTab(self)
        self.device_tab.selection_changed.connect(self.sensors_tab.set_devices)
        self.device_tab.detection_started.connect(self.on_detection_started)
        self.device_tab.configuration_check_requested.connect(self.recheck_configuration)
        self.device_tab.configuration_checked.connect(self.finish_configuration_check)
        self.device_tab.serial_check_requested.connect(self.check_serial_settings)
        self.data_tab = DataTab(self.configured_instruments, self)
        self.data_tab.is_port_present = self.device_tab.is_port_present
        self.data_tab.presence_checked.connect(self.device_tab.set_presence)
        self.data_tab.detected_serial_settings_accepted.connect(self.device_tab.apply_detected_serial_settings)
        self.graph_tab = GraphTab(self.data_tab)
        self.data_tab.acquisition_active.connect(self.on_acquisition_active)

        self.tabs.add_page(self.device_tab, "Device Setup")
        self.tabs.add_page(self.sensors_tab, "Sensors")
        self.tabs.add_page(self.data_tab, "Scan and Data")
        self.tabs.add_page(self.graph_tab, "Graph")
        self.setMinimumHeight(600)
        self._update_minimum_width()
        self.resize(self.minimumWidth(), min(850, self.screen().availableGeometry().height() - 64))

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
        bind_text(menu_bar.addAction("", self.show_settings), "Settings")
        bind_text(menu_bar.addAction("", self.show_about), "About")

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
            self.graph_tab.update_graph_language()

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

    def _update_minimum_width(self):
        """Allow the sensor table to scroll if it is wider than the screen."""
        width = max(800, self.sensors_tab.minimum_table_width() + 12)
        self.setMinimumWidth(min(width, self.screen().availableGeometry().width()))

    def _retranslate(self):
        """Refresh menu actions, tab labels and translated content in place."""
        retranslate_widgets(self)
        self.tabs.retranslate()
        self.device_tab.retranslate()
        self.sensors_tab.retranslate()
        self.data_tab.retranslate()
        self.graph_tab.retranslate()
        self._update_minimum_width()

    def show_about(self) -> None:
        """Display the application version and contributors."""
        MessageBox.about(
            self, tr("About DATAC"),
            f"<h3>DATAC</h3><p>Version {APPLICATION_VERSION}</p>"
            f"<p><strong>{tr('Contributors')}</strong></p>"
            '<p style="margin-left: 16px; margin-top: 0">'
            "Damien THOMAS<br>Elyamine DAHMANA</p>",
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
            self.close_after_acquisition = True
            if not confirm_yes_no(
                self, tr("Acquisition running"),
                tr("An acquisition is running. Stop it and close Datac?"),
            ):
                self.close_after_acquisition = False
                return
            self.tabs.attach_all()
            if self.data_tab.worker is None:
                event.accept()
            else:
                self.data_tab.worker.finished.connect(self._finish_close)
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
        recorded = self.data_tab.acquisition
        acquisition = acquisition_snapshot(self.configured_instruments(), recorded)
        try:
            decimal = self.settings.value("acquisition/decimal_separator", ".", type=str)
            write_acquisition_copy(path, acquisition, decimal, replace_existing)
        except (OSError, ValueError, csv.Error) as exc:
            MessageBox.critical(self, tr("Save failed"), str(exc))
            return False

        if recorded is not None:
            if acquisition.columns is not None:
                recorded.source = path
                recorded.source_rows = len(acquisition.samples)
            elif recorded.source is not None and recorded.source.resolve() == path.resolve():
                recorded.source = None
                recorded.source_rows = 0
        remember_dialog_directory(self.settings, SAVE_DIRECTORY, path)
        if acquisition.columns is None:
            message = tr("Configuration saved to:\n{filename}", filename=path)
            if recorded is not None and recorded.samples:
                message += "\n\n" + tr("The previous measurements belong to a different configuration.")
        else:
            message = tr("Acquisition file saved to:\n{filename}", filename=path)
        MessageBox.information(self, tr("Saved"), message)
        return True

    def load_acquisition(self):
        """Read a DATAC file and verify its instruments before applying it."""
        if self.data_tab.worker is not None:
            MessageBox.information(self, tr("Acquisition stopping"),
                                    tr("Wait for the acquisition to stop before loading a file."))
            return
        if self.device_tab.is_detecting():
            MessageBox.information(self, tr("Detection running"), tr("Wait for detection to finish before loading."))
            return

        filename, _ = choose_file(
            self, tr("Load acquisition file"),
            dialog_directory(self.settings, LOAD_DIRECTORY, LEGACY_DIRECTORY),
            tr("Acquisition files (*.csv *.xlsx)"),
        )
        if not filename:
            return
        try:
            acquisition = read_acquisition(filename)
            instruments = deepcopy(acquisition.instruments)
            self.device_tab.prepare_configuration(instruments, acquisition.has_channels)
        except (OSError, ValueError, csv.Error) as exc:
            MessageBox.critical(self, tr("Load failed"), str(exc))
            return

        remember_dialog_directory(self.settings, LOAD_DIRECTORY, filename)
        self.pending_acquisition = acquisition
        self.check_configuration(instruments, acquisition.has_channels)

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
        self.device_tab.setEnabled(False)
        self.device_tab.check_configuration(instruments, serial_check=serial_check)

    def finish_configuration_check(self, detected, error):
        """Apply the verified configuration and report unavailable devices or serial mismatches."""
        instruments, has_channels = self.pending_configuration
        acquisition = self.pending_acquisition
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

        devices = self.device_tab.prepare_configuration(instruments, has_channels, detected)
        self.device_tab.apply_configuration(devices, detected)
        for instrument in instruments:
            section = self.sensors_tab.instrument_sections[instrument.port]
            section.apply_channel_settings(instrument.channels)
            section.name_edit.setText(instrument.name)
        if acquisition is not None:
            for original, configured in zip(acquisition.instruments, instruments):
                if not original.default_name:
                    original.default_name = self.sensors_tab.instrument_sections[configured.port].default_name
            self.data_tab.load_acquisition(acquisition)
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

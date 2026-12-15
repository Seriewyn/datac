# devicetab.py

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional

from pyvisa import VisaIOError
from PySide6.QtCore import QEvent, QObject, QSettings, QSize, QThread, Signal, Slot, Qt
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QListWidget,
    QListWidgetItem,
    QGroupBox,
    QGridLayout,
    QComboBox,
    QProgressBar,
    QScrollArea,
    QFrame,
    QSizePolicy,
    QSpacerItem,
    QSplitter,
)

# You need these available from your instrument module
# - DeviceManager (as you already have)
# - VisaDevice base class (so we can detect "generic"/unknown)
from ui.appearance import action_icon
from acquisition.configuration import InstrumentSettings
from instruments.device_manager import DeviceManager
from instruments.drivers import ChannelSpec, IDN, VisaDevice, device_class_for_model
from instruments.serial_probe import SerialGuess
from instruments.simulator import SimulatedScanner
from tabs.table_style import soften_table_selection

from localization import bind_choices, bind_text, tr
from ui.messages import MessageBox


# ---------------------------
# Models
# ---------------------------

@dataclass
class DetectedDevice:
    """Carry detected VISA identity, channel capabilities and connection status to the UI."""
    resource_name: str
    idn: str
    model: str
    manufacturer: str
    is_serial: bool
    recognized: bool
    device_class_name: str
    ui_config_spec: List[Dict[str, Any]]  # list of {key,label,choices}
    channels: tuple[ChannelSpec, ...] = ()
    unread_slots: tuple[int, ...] = ()
    channel_error: bool = False
    present: bool = True
    serial_settings: SerialGuess | None = None


# ---------------------------
# Device state marks
# ---------------------------

class DeviceState(Enum):
    """Describe the displayed selection state of a detected instrument."""
    NOT_SELECTED = 0
    SELECTED_SAVED = 2


STATE_TOOLTIP = {
    DeviceState.NOT_SELECTED: "Not selected",
    DeviceState.SELECTED_SAVED: "Selected (config ready)",
}


# ---------------------------
# UI config spec extraction
# ---------------------------

def _normalize_ui_spec(spec: Any) -> List[Dict[str, Any]]:
    """
    Ensure UI_CONFIG becomes a list of dicts: {key,label,choices}.
    """
    if not spec:
        return []
    if not isinstance(spec, list):
        return []
    out: List[Dict[str, Any]] = []
    for row in spec:
        if not isinstance(row, dict):
            continue
        key = row.get("key")
        label = row.get("label", key)
        choices = row.get("choices", [])
        if not key or not isinstance(choices, (list, tuple)) or len(choices) == 0:
            continue
        out.append({"key": str(key), "label": str(label), "choices": list(choices),
                    "default": row.get("default")})
    return out


def get_device_ui_spec(device_obj: Any) -> List[Dict[str, Any]]:
    """
    Device class defines which params appear + allowed values.
    Supports:
      - class attribute UI_CONFIG = [...]
      - @classmethod ui_config() -> [...]
    """
    cls = device_obj.__class__
    if hasattr(cls, "UI_CONFIG"):
        return _normalize_ui_spec(getattr(cls, "UI_CONFIG"))
    if hasattr(cls, "ui_config") and callable(getattr(cls, "ui_config")):
        try:
            return _normalize_ui_spec(cls.ui_config())
        except Exception:
            return []
    return []


# ---------------------------
# Worker: Detection in background thread
# ---------------------------

class DetectWorker(QObject):
    """Probe VISA resources and emit instrument descriptions from a background thread."""
    device_found = Signal(object)
    finished = Signal()
    error = Signal(str)

    def __init__(self, instruments=(), *, serial_check=False, simulate=0):
        """Store the instruments and the type of verification requested."""
        super().__init__()
        self.instruments = instruments
        self.serial_check = serial_check
        self.simulate = simulate

    @staticmethod
    def _load_serial_settings(cache: QSettings, resources: tuple[str, ...]) -> dict[str, SerialGuess]:
        """Decode per-resource serial settings from the persistent detection cache."""
        guesses = {}
        for resource in resources:
            if not resource.upper().startswith("ASRL"):
                continue
            guess = SerialGuess.from_cache(cache.value(resource))
            if guess is not None:
                guesses[resource] = guess
        return guesses

    @Slot()
    def run(self) -> None:
        """Discover instruments, publish their details and close the detection manager."""
        dm = None
        try:
            cache = QSettings("DATAC", "DATAC")
            cache.beginGroup("serial_detection")

            def publish(dev: VisaDevice) -> None:
                """Convert a discovered VISA device to data that the UI can safely use."""
                idn = dev.idn
                manufacturer = idn.manufacturer
                model = idn.model
                idn_str = ",".join([manufacturer, model, idn.serial, idn.firmware]).strip(",")
                res = dev.resource_name
                is_serial = res.upper().startswith("ASRL")

                ui_spec = get_device_ui_spec(dev) if is_serial else []
                settings = dev.serial_settings
                if settings is not None:
                    cache.setValue(res, [
                        settings.baud_rate, settings.data_bits, int(settings.parity),
                        int(settings.stop_bits), int(settings.flow_control),
                    ])
                    defaults = settings.as_config()
                    for row in ui_spec:
                        row["default"] = defaults.get(row["key"], row["default"])

                recognized = dev.supports_resource(res)

                channels, unread_slots = (), ()
                channel_error = False
                if recognized and not self.serial_check:
                    try:
                        channels, unread_slots = dev.scan_channels()
                    except (VisaIOError, OSError, ValueError):
                        channel_error = True

                self.device_found.emit(
                    DetectedDevice(
                        resource_name=res,
                        idn=idn_str,
                        model=model,
                        manufacturer=manufacturer,
                        is_serial=is_serial,
                        recognized=recognized,
                        device_class_name=dev.__class__.__name__,
                        ui_config_spec=ui_spec,
                        channels=channels,
                        unread_slots=unread_slots,
                        channel_error=channel_error,
                        serial_settings=settings,
                    )
                )

            if self.simulate:
                configured_ports = {instrument.port for instrument in self.instruments}
                for device in SimulatedScanner.connected(self.simulate):
                    if not self.serial_check or device.resource_name in configured_ports:
                        publish(device)
                self.finished.emit()
                return

            dm = DeviceManager()
            configured_ports = tuple(instrument.port for instrument in self.instruments)
            listed_ports = dm.list_resources()
            resources = configured_ports if self.serial_check else tuple(dict.fromkeys(
                (*listed_ports, *configured_ports)
            ))
            preferred = self._load_serial_settings(cache, resources)
            for instrument in self.instruments:
                if instrument.port.upper().startswith("ASRL"):
                    driver = device_class_for_model(instrument.model)
                    preferred[instrument.port] = driver.serial_settings_from_config(
                        instrument.serial, preferred.get(instrument.port),
                    )

            dm.discover(
                resources=resources,
                preferred_serial_settings=preferred,
                on_device=publish,
            )
            cache.sync()
            self.finished.emit()

        except Exception as e:
            self.error.emit(f"{type(e).__name__}: {e}")
        finally:
            if dm is not None:
                dm.close()


# ---------------------------
# Selected device card widget (dynamic)
# ---------------------------

class SelectedDeviceWidget(QFrame):
    """
    Builds config controls from the device-class-provided spec.
    Auto-saves (signals) on any change.
    """
    configChanged = Signal(str, dict)  # resource_name, config dict

    def __init__(
        self,
        detected: DetectedDevice,
        initial_cfg: Optional[Dict[str, Any]] = None,
        parent=None,
    ) -> None:
        """Build the device card and restore its saved serial settings when applicable."""
        super().__init__(parent)
        self.detected = detected
        self.resource_name = detected.resource_name

        self._reverting = False
        self._widgets: Dict[str, QComboBox] = {}  # key -> combo

        self.setFrameShape(QFrame.StyledPanel)
        self.setFrameShadow(QFrame.Raised)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 7, 10, 7)
        root.setSpacing(5)

        heading = QHBoxLayout()
        title = QLabel(detected.model or detected.resource_name)
        title.setTextFormat(Qt.TextFormat.PlainText)
        font = title.font()
        font.setWeight(QFont.Weight.DemiBold)
        title.setFont(font)
        heading.addWidget(title)
        if detected.model:
            address = QLabel(f"({detected.resource_name})")
            address.setTextFormat(Qt.TextFormat.PlainText)
            address.setStyleSheet("color: palette(placeholder-text);")
            heading.addWidget(address)
        heading.addStretch()
        root.addLayout(heading)

        lbl_idn = QLabel(detected.idn) if detected.idn else bind_text(QLabel(), "IDN: (unknown)")
        lbl_idn.setTextFormat(Qt.TextFormat.PlainText)
        lbl_idn.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        lbl_idn.setWordWrap(True)
        lbl_idn.setMaximumWidth(620)
        lbl_idn.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(lbl_idn)
        self.presence_label = QLabel()
        root.addWidget(self.presence_label)
        self.set_presence(detected.present)
        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(4)
        form.setColumnStretch(4, 1)
        root.addLayout(form)

        # Build controls from spec
        for index, row in enumerate(detected.ui_config_spec):
            key = row["key"]
            label = row["label"]
            choices = row["choices"]
            default = row.get("default")

            combo = QComboBox()
            combo.setMaximumWidth(240)
            combo.setEnabled(len(choices) > 1)
            # Store as strings for display, but we keep original in mapping
            bind_choices(combo, ((str(choice), choice) for choice in choices))
            if default is not None:
                for i in range(combo.count()):
                    if combo.itemData(i) == default or str(combo.itemData(i)) == str(default):
                        combo.setCurrentIndex(i)
                        break

            combo.currentIndexChanged.connect(self._emit_changed)

            self._widgets[key] = combo
            grid_row, pair = divmod(index, 2)
            field_label = bind_text(QLabel(), label)
            field_label.setBuddy(combo)
            form.addWidget(field_label, grid_row, pair * 2)
            form.addWidget(combo, grid_row, pair * 2 + 1)

        if detected.is_serial:
            self.serial_hint = bind_text(QLabel(), "Match these settings to the instrument's front panel.")
            self.serial_hint.setWordWrap(True)
            root.addWidget(self.serial_hint)
            self.check_settings_button = bind_text(QPushButton(), "Check settings")
            root.addWidget(self.check_settings_button, alignment=Qt.AlignmentFlag.AlignLeft)

        if detected.model.upper() in ("34972A", "DAQ970A"):
            root.addWidget(bind_text(QLabel(), "USB/LAN connection. No serial settings required."))

        # Apply initial config (or default first choices)
        if initial_cfg:
            self.apply_config(initial_cfg)
        else:
            # initialize internal config using current defaults
            self.apply_config(self.get_config())
        self._update_warning_colors()

    def changeEvent(self, event):
        """Refresh the color of device warnings after a palette change."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "presence_label"):
            self._update_warning_colors()

    def _update_warning_colors(self):
        """Match warning text to the current light or dark palette."""
        color = "#b71c1c" if self.palette().window().color().lightness() > 127 else "#ff8080"
        stylesheet = f"color: {color}"
        self.presence_label.setStyleSheet(stylesheet)
        if hasattr(self, "serial_hint"):
            self.serial_hint.setStyleSheet(stylesheet)

    def set_presence(self, present: bool) -> None:
        """Show or hide the unavailable-device message."""
        bind_text(self.presence_label, "Instrument unavailable. Reconnect it and click Detect.")
        self.presence_label.setVisible(not present)

    def apply_config(self, cfg: Dict[str, Any]) -> None:
        """Apply saved options without treating them as new user edits."""
        self._reverting = True
        try:
            for key, combo in self._widgets.items():
                if key not in cfg:
                    continue
                wanted = cfg[key]

                # Prefer typed values. CSV settings arrive as strings.
                found_idx = next((index for index in range(combo.count())
                                  if combo.itemData(index) == wanted), -1)
                if found_idx < 0:
                    wanted_str = str(wanted)
                    found_idx = next((i for i in range(combo.count())
                                      if str(combo.itemData(i)) == wanted_str), -1)

                if found_idx >= 0:
                    combo.setCurrentIndex(found_idx)
        finally:
            self._reverting = False
        self.update_serial_hint()

    def update_serial_hint(self):
        """Compare the selected and detected settings and update the RS-232 hint."""
        if not self.detected.is_serial:
            return
        driver = device_class_for_model(self.detected.model)
        settings = {key: str(value) for key, value in self.get_config().items()}
        selected = driver.serial_settings_from_config(settings)
        detected = self.detected.serial_settings
        self.serial_hint.setVisible(selected != detected)

    def get_config(self) -> Dict[str, Any]:
        """Read the selected values using their original types when available."""
        cfg: Dict[str, Any] = {}
        for key, combo in self._widgets.items():
            # prefer userData (original type) when available
            data = combo.currentData()
            cfg[key] = data if data is not None else combo.currentText()
        return cfg

    @Slot()
    def _emit_changed(self) -> None:
        """Report user edits and keep the serial settings hint visible until verification."""
        if self._reverting:
            return
        if self.detected.is_serial:
            self.serial_hint.show()
        self.configChanged.emit(self.resource_name, self.get_config())


# ---------------------------
# Main tab widget
# ---------------------------

class DeviceTab(QWidget):
    """Maintain detected instruments, selected cards and verification state."""
    selection_changed = Signal(list)
    detection_started = Signal()
    configuration_check_requested = Signal()
    configuration_checked = Signal(list, str)
    serial_check_requested = Signal(str)

    def __init__(self, parent=None, *, simulate=0) -> None:
        """Build the device list, detection controls and selected instrument panel."""
        super().__init__(parent)

        self.simulate = simulate
        self._detected: List[DetectedDevice] = []
        self._selected: Dict[str, DetectedDevice] = {}
        self._configs: Dict[str, Dict[str, Any]] = {}       # always current in-memory config
        self._selected_widgets: Dict[str, SelectedDeviceWidget] = {}

        self._thread: Optional[QThread] = None
        self._worker: Optional[DetectWorker] = None
        self._verification_results = None
        self._verification_error = ""
        self._detecting = False

        # ---- UI Layout ----
        page = QHBoxLayout(self)
        page.addStretch(1)
        content = QWidget()
        content.setMaximumWidth(1200)
        root = QVBoxLayout(content)
        page.addWidget(content, stretch=20)
        page.addStretch(1)
        title = bind_text(QLabel(), "Configure and connect to instruments")
        root.addWidget(title, alignment=Qt.AlignmentFlag.AlignLeft)

        # Detect row
        detect_row = QHBoxLayout()
        self.detect_button = bind_text(QPushButton(), "Detect")
        self.detect_button.clicked.connect(self.detect_devices)
        detect_row.addWidget(self.detect_button)

        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setVisible(False)
        self.busy.setFixedHeight(10)
        detect_row.addWidget(self.busy)

        detect_row.addStretch(1)
        detect_row.addItem(QSpacerItem(20, 20, QSizePolicy.Expanding, QSizePolicy.Minimum))
        root.addLayout(detect_row)

        # Detected devices group
        detected_box = bind_text(QGroupBox(), "Available devices", "setTitle")
        detected_layout = QVBoxLayout(detected_box)

        self.detected_list = QListWidget()
        self.detected_list.setIconSize(QSize(22, 22))
        self.detected_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.detected_list.installEventFilter(self)
        soften_table_selection(self.detected_list)
        self.detected_list.itemSelectionChanged.connect(self._update_selection_actions)
        detected_layout.addWidget(self.detected_list)

        action_row = QHBoxLayout()
        self.select_button = bind_text(QPushButton(), "Select")
        self.select_button.setEnabled(False)
        self.select_button.clicked.connect(self.select_detected_device)
        action_row.addWidget(self.select_button)

        self.deselect_button = bind_text(QPushButton(), "Deselect")
        self.deselect_button.setEnabled(False)
        self.deselect_button.clicked.connect(self.deselect_detected_device)
        action_row.addWidget(self.deselect_button)

        action_row.addItem(QSpacerItem(20, 20, QSizePolicy.Expanding, QSizePolicy.Minimum))
        detected_layout.addLayout(action_row)

        # Selected devices group (scrollable)
        selected_box = bind_text(QGroupBox(), "Configuration of selected devices", "setTitle")
        selected_layout = QVBoxLayout(selected_box)

        self.selected_scroll = QScrollArea()
        self.selected_scroll.setWidgetResizable(True)

        self.selected_container = QWidget()
        self.selected_container_layout = QVBoxLayout(self.selected_container)
        self.selected_container_layout.setContentsMargins(0, 0, 0, 0)
        self.selected_container_layout.setSpacing(10)
        self.selected_container_layout.addStretch(1)

        self.selected_scroll.setWidget(self.selected_container)
        selected_layout.addWidget(self.selected_scroll)

        self.device_splitter = QSplitter(Qt.Orientation.Vertical)
        self.device_splitter.setChildrenCollapsible(False)
        self.device_splitter.setHandleWidth(7)
        self.device_splitter.addWidget(detected_box)
        self.device_splitter.addWidget(selected_box)
        self.device_splitter.setSizes([300, 500])
        root.addWidget(self.device_splitter, stretch=1)

        self._show_no_devices_placeholder()

    # ---------------------------
    # Thread safety helpers
    # ---------------------------

    def is_detecting(self) -> bool:
        """Return whether the background detection thread is still running."""
        t = self._thread
        if t is None:
            return False
        try:
            return t.isRunning()
        except RuntimeError:
            self._thread = None
            self._worker = None
            return False

    def _cleanup_thread_refs(self) -> None:
        """Release detection state and publish the completed verification results."""
        self._thread = None
        self._worker = None
        if self._verification_results is not None:
            results = self._verification_results
            self._verification_results = None
            self._set_detecting(False)
            self.configuration_checked.emit(results, self._verification_error)

    def _collect_verified_device(self, device):
        """Add a detected device to the current verification results."""
        self._verification_results.append(device)

    def _record_verification_error(self, message):
        """Store the detection error for the verification result."""
        self._verification_error = message

    def set_presence(self, results):
        """Update availability for selected instruments reported by the acquisition."""
        for port, present in results.items():
            if port in self._selected:
                self._selected[port].present = present
                self._selected_widgets[port].set_presence(present)

    def is_port_present(self, port):
        """Return whether the selected instrument at this resource is available."""
        return port in self._selected and self._selected[port].present

    def set_detected_serial_settings(self, port, settings):
        """Update the serial settings observed during a device check."""
        if port in self._selected:
            self._selected[port].serial_settings = settings
            self._selected_widgets[port].update_serial_hint()

    def apply_detected_serial_settings(self, port, settings):
        """Copy the detected RS-232 settings to the selected device form."""
        card = self._selected_widgets.get(port)
        if card is None:
            return
        self._selected[port].serial_settings = settings
        card.apply_config(settings.as_config())
        self._on_device_config_changed(port, card.get_config())

    # ---------------------------
    # UI helpers
    # ---------------------------

    def _set_detecting(self, detecting: bool) -> None:
        """Update progress and selection controls while discovery is running."""
        self._detecting = detecting
        self.detect_button.setEnabled(not detecting)
        self.busy.setVisible(detecting)
        self._update_selection_actions()

    def _show_no_devices_placeholder(self) -> None:
        """Show the empty discovery result and disable selection buttons."""
        self.detected_list.clear()
        item = QListWidgetItem(tr("No devices detected."))
        item.setFlags(Qt.NoItemFlags)
        self.detected_list.addItem(item)
        self.select_button.setEnabled(False)
        self.deselect_button.setEnabled(False)

    def retranslate(self):
        """Rebuild text and status tooltips for the existing detected rows."""
        for index in range(self.detected_list.count()):
            item = self.detected_list.item(index)
            resource = item.data(Qt.UserRole)
            if resource is None:
                item.setText(tr("No devices detected."))
            else:
                device = self._find_detected(resource)
                item.setText(self._detected_title(device))
                self._apply_item_state(item)

    def _state_for_resource(self, resource_name: str) -> DeviceState:
        """Report whether the resource is in the current selection."""
        if resource_name not in self._selected:
            return DeviceState.NOT_SELECTED
        # we always auto-save in memory, so selected means saved-ready
        return DeviceState.SELECTED_SAVED

    def _apply_item_state(self, item: QListWidgetItem) -> None:
        """Render the status icon and tooltip for an instrument row."""
        res = item.data(Qt.UserRole)
        if res is None:
            return
        state = self._state_for_resource(res)
        symbol = "cross" if state == DeviceState.NOT_SELECTED else "check"
        item.setIcon(action_icon(self.palette(), symbol, size=22, stroke=3))
        device = self._find_detected(res)
        tooltip = STATE_TOOLTIP[state] if device.recognized else (
            "Device not recognized (no driver/UI schema). Cannot be selected."
        )
        item.setToolTip(tr(tooltip))

    def changeEvent(self, event):
        """Recolor the detected-device status icons after a palette change."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "detected_list"):
            self._refresh_detected_states()

    def _refresh_detected_states(self) -> None:
        """Refresh the status indicator on each detected row."""
        for i in range(self.detected_list.count()):
            it = self.detected_list.item(i)
            if it.data(Qt.UserRole) is None:
                continue
            self._apply_item_state(it)

    @Slot(object)
    def _append_detected(self, d: DetectedDevice) -> None:
        """Add one discovery result to the list and initialize the current selection."""
        if not self._detected:
            self.detected_list.clear()
        self._detected.append(d)
        item = QListWidgetItem(self._detected_title(d))
        item.setData(Qt.UserRole, d.resource_name)
        self._apply_item_state(item)
        self.detected_list.addItem(item)
        if self.detected_list.currentItem() is None:
            self.detected_list.setCurrentRow(0)

    @staticmethod
    def _detected_title(device):
        """Build the resource label with its model and recognition status."""
        title = device.resource_name
        if device.model:
            title += f" — {device.model}"
        if not device.recognized:
            title += " " + tr(" (unrecognized)")
        return title

    def _find_detected(self, resource_name: str) -> Optional[DetectedDevice]:
        """Find a detected device by its VISA address."""
        for d in self._detected:
            if d.resource_name == resource_name:
                return d
        return None

    def _insert_selected_widget(self, w: SelectedDeviceWidget) -> None:
        """Place the selected device card above the layout's trailing spacer."""
        stretch_item = self.selected_container_layout.takeAt(self.selected_container_layout.count() - 1)
        self.selected_container_layout.addWidget(w)
        self.selected_container_layout.addItem(stretch_item)

    def _remove_selected_widget(self, resource_name: str) -> None:
        """Detach and dispose of a selected device card."""
        w = self._selected_widgets.pop(resource_name, None)
        if w is not None:
            w.setParent(None)
            w.deleteLater()

    def instrument_settings(self) -> list[InstrumentSettings]:
        """Return the saved serial and identity fields for each selected instrument."""
        return [
            InstrumentSettings(
                device.model, port,
                {key: str(value) for key, value in self._configs[port].items()},
                device.idn,
            )
            for port, device in self._selected.items()
        ]

    def prepare_configuration(
        self, instruments: list[InstrumentSettings], has_channels: bool, detected_devices=()
    ) -> list[tuple[DetectedDevice, dict]]:
        """Validate loaded instrument settings and pair them with discovery results."""
        prepared = []
        for saved in instruments:
            driver = device_class_for_model(saved.model)
            if driver is VisaDevice:
                raise ValueError(tr("Unsupported instrument model {model}.", model=saved.model))
            if not driver.supports_resource(saved.port):
                raise ValueError(tr("Scanning is unavailable for {model} on {port}.",
                                    model=saved.model, port=saved.port))
            is_serial = saved.port.upper().startswith("ASRL")
            spec = _normalize_ui_spec(driver.UI_CONFIG) if is_serial else []
            detected = next((device for device in detected_devices
                             if device.resource_name == saved.port
                             and IDN.parse(device.idn).matches(saved.model, saved.idn)), None)
            if detected is not None:
                spec = detected.ui_config_spec or spec

            config = {}
            for row in spec:
                key = row["key"]
                if len(row["choices"]) == 1:
                    config[key] = row["choices"][0]
                    continue
                value = saved.serial.get(key, "")
                if value:
                    match = next((option for option in row["choices"]
                                  if str(option).casefold() == value.casefold()), None)
                    if match is None:
                        raise ValueError(tr("Invalid {setting} for {port}.", setting=tr(row["label"]), port=saved.port))
                    config[key] = match

            idn = detected.idn if detected else saved.idn
            channels = tuple(ch.spec for ch in saved.channels)
            if detected is not None and (not has_channels or not channels):
                channels = detected.channels
            prepared.append((DetectedDevice(
                resource_name=saved.port,
                idn=idn,
                model=saved.model,
                manufacturer=IDN.parse(idn).manufacturer,
                is_serial=is_serial,
                recognized=True,
                device_class_name=driver.__name__,
                ui_config_spec=spec,
                channels=channels,
                present=detected is not None,
                serial_settings=detected.serial_settings if detected else None,
            ), config))
        return prepared

    def apply_configuration(self, devices: list[tuple[DetectedDevice, dict]], detected_devices) -> None:
        """Replace the selection with the verified configuration and refresh available devices."""
        saved_ports = {device.resource_name for device, _ in devices}
        other_devices = [device for device in detected_devices
                         if device.resource_name not in saved_ports]
        self._clear_selection()
        self._detected.clear()
        self.detected_list.clear()
        for device, config in devices:
            self._append_detected(device)
            self._add_selected_device(device, config)
        for device in other_devices:
            self._append_detected(device)
        self._publish_selection()

    def _clear_selection(self) -> None:
        """Remove all selected cards and notify the sensor tab."""
        for resource in list(self._selected_widgets):
            self._remove_selected_widget(resource)
        self._selected.clear()
        self._configs.clear()
        self.selection_changed.emit([])

    # ---------------------------
    # Slots
    # ---------------------------

    @Slot()
    def detect_devices(self) -> None:
        """Rediscover devices or verify the current selection."""
        if self.is_detecting():
            MessageBox.information(self, tr("Detection running"), tr("Detection is already running."))
            return
        if self._selected:
            self.configuration_check_requested.emit()
            return

        self.detection_started.emit()
        self._set_detecting(True)
        self._clear_selection()
        self._detected.clear()
        self.detected_list.clear()

        self._start_detection()

    def check_configuration(self, instruments, *, serial_check=False):
        """Collect discovery results for the supplied instruments as a verification run."""
        self._verification_results = []
        self._verification_error = ""
        self._set_detecting(True)
        self._start_detection(instruments, serial_check=serial_check)

    def _start_detection(self, instruments=(), *, serial_check=False):
        """Create the detection thread and connect the appropriate result handlers."""
        self._thread = QThread(self)
        self._worker = DetectWorker(instruments, serial_check=serial_check, simulate=self.simulate)
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        if self._verification_results is None:
            self._worker.device_found.connect(self._append_detected)
            self._worker.finished.connect(self._on_detect_finished)
            self._worker.error.connect(self._on_detect_error)
        else:
            self._worker.device_found.connect(self._collect_verified_device)
            self._worker.error.connect(self._record_verification_error)

        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.error.connect(self._thread.quit)
        self._worker.error.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._cleanup_thread_refs)
        self._thread.finished.connect(self._thread.deleteLater)

        self._thread.start()

    @Slot()
    def _on_detect_finished(self) -> None:
        """Restore the discovery controls and show an empty result if applicable."""
        self._set_detecting(False)
        if not self._detected:
            self._show_no_devices_placeholder()

    @Slot(str)
    def _on_detect_error(self, msg: str) -> None:
        """Restore the discovery controls and present the discovery error."""
        self._set_detecting(False)
        MessageBox.critical(self, tr("Detection error"), msg)
        if not self._detected:
            self._show_no_devices_placeholder()

    def eventFilter(self, watched, event):
        if (watched is self.detected_list and event.type() == QEvent.Type.KeyPress
                and event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)):
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.select_detected_device()
                return True
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self.deselect_detected_device()
                return True
        return super().eventFilter(watched, event)

    def _highlighted_devices(self):
        """Return the highlighted instruments in list order."""
        items = sorted(self.detected_list.selectedItems(), key=self.detected_list.row)
        resources = [item.data(Qt.UserRole) for item in items]
        return [device for resource in resources if (device := self._find_detected(resource)) is not None]

    @Slot()
    def _update_selection_actions(self):
        """Enable each action when at least one highlighted instrument supports it."""
        devices = self._highlighted_devices()
        self.select_button.setEnabled(not self._detecting and any(
            device.recognized and device.resource_name not in self._selected for device in devices
        ))
        self.deselect_button.setEnabled(not self._detecting and any(
            device.resource_name in self._selected for device in devices
        ))

    def _publish_selection(self):
        self._refresh_detected_states()
        self._update_selection_actions()
        self.selection_changed.emit(list(self._selected.values()))

    @Slot()
    def select_detected_device(self) -> None:
        """Add highlighted supported instruments in a single selection update."""
        if self._detecting:
            return
        devices = [device for device in self._highlighted_devices()
                   if device.recognized and device.resource_name not in self._selected]
        for device in devices:
            self._add_selected_device(device, self._configs.get(device.resource_name))
        if devices:
            self._publish_selection()

    def _add_selected_device(self, device: DetectedDevice, config: Optional[dict]) -> None:
        """Store the selected device, create its card and capture the card settings."""
        resource = device.resource_name
        self._selected[resource] = device
        card = SelectedDeviceWidget(device, initial_cfg=config)
        card.configChanged.connect(self._on_device_config_changed)
        if device.is_serial:
            card.check_settings_button.clicked.connect(
                lambda: self.serial_check_requested.emit(resource)
            )
        self._selected_widgets[resource] = card
        self._insert_selected_widget(card)

        current_config = card.get_config()
        self._configs[resource] = current_config

    @Slot()
    def deselect_detected_device(self) -> None:
        """Remove the highlighted instruments from the configured selection."""
        if self._detecting:
            return
        resources = [device.resource_name for device in self._highlighted_devices()
                     if device.resource_name in self._selected]
        for resource in resources:
            self._selected.pop(resource)
            self._configs.pop(resource, None)
            self._remove_selected_widget(resource)
        if resources:
            self._publish_selection()

    @Slot(str, dict)
    def _on_device_config_changed(self, resource_name: str, cfg: Dict[str, Any]) -> None:
        """Keep the latest card configuration and refresh the list indicators."""
        self._configs[resource_name] = cfg
        self._refresh_detected_states()

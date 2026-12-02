"""Run and record an acquisition independently of the Qt tab that controls it."""

from contextlib import ExitStack
from datetime import datetime
from threading import Condition, Event, TIMEOUT_MAX
from time import monotonic

from PySide6.QtCore import QSettings, QThread, Signal
from pyvisa import VisaIOError

from acquisition.files import AcquisitionRecorder, AcquisitionSample, RecordingError, scanned_channels
from instruments.drivers import scan_device
from instruments.serial_probe import SerialGuess
from localization import tr


class ScanWorker(QThread):
    """Configure instruments and acquire sweeps on a worker thread."""
    readings_ready = Signal(object)
    recording_completed = Signal(str)
    failed = Signal(str)
    recording_failed = Signal(str)
    presence_checked = Signal(dict)
    serial_choice_requested = Signal(str, str, str, str, str)
    detected_serial_settings_accepted = Signal(str, object)

    def __init__(self, acquisition, delay, interval, duration, path, decimal, replace_existing, parent=None):
        """Store timing, destination and cancellation state for the acquisition."""
        super().__init__(parent)
        self.acquisition = acquisition
        self.delay = delay
        self.interval = interval
        self.duration = duration
        self.path = path
        self.decimal = decimal
        self.replace_existing = replace_existing
        self.cancelled = Event()
        self.state_changed = Condition()
        self.paused = False
        self.serial_choice = None

    def choose_serial_settings(self, choice):
        """Deliver the selected recovery action to the waiting worker."""
        with self.state_changed:
            self.serial_choice = choice
            self.state_changed.notify_all()

    def _verify_identity(self, device, instrument):
        """Check that the VISA resource still corresponds to the saved instrument."""
        identity = device.identify()
        if not identity.manufacturer or not identity.model:
            raise OSError(tr("The instrument returned an incomplete identification response."))
        if not identity.matches(instrument.model, instrument.idn):
            raise ValueError(tr("Different instrument responded ({model}, {serial}).",
                                model=identity.model, serial=identity.serial))

    def _verify_connection(self, device, instrument):
        """Verify the instrument and request a user choice if serial probing finds a mismatch."""
        saved = device.serial_settings if instrument.port.upper().startswith("ASRL") else None
        try:
            self._verify_identity(device, instrument)
            return True
        except (VisaIOError, OSError) as exc:
            if saved is None or self.cancelled.is_set():
                raise
            failure = str(exc)
            device.close()

        cache = QSettings("DATAC", "DATAC")
        cache.beginGroup("serial_detection")
        preferred = SerialGuess.from_cache(cache.value(instrument.port))
        identity, detected = device.probe_serial_settings(preferred, self.cancelled.is_set)
        if self.cancelled.is_set():
            return False
        if identity is None or not identity.matches(instrument.model, instrument.idn):
            raise OSError(failure)
        if detected == saved:
            self._verify_identity(device, instrument)
            return True

        self.presence_checked.emit({instrument.port: True})
        while not self.cancelled.is_set():
            with self.state_changed:
                self.serial_choice = None
                self.serial_choice_requested.emit(
                    f"{instrument.model} ({instrument.port})", saved.describe(),
                    detected.describe(), "\n".join(saved.differences_from(detected)), failure,
                )
                self.state_changed.wait_for(
                    lambda: self.serial_choice is not None or self.cancelled.is_set()
                )
                choice = self.serial_choice
            if self.cancelled.is_set() or choice == "cancel":
                return False
            device.serial_settings = detected if choice == "detected" else saved
            try:
                self._verify_identity(device, instrument)
                if choice == "detected":
                    instrument.serial.update({key: str(value) for key, value in detected.as_config().items()})
                    self.detected_serial_settings_accepted.emit(instrument.port, detected)
                return True
            except (VisaIOError, OSError) as exc:
                if choice == "detected":
                    raise
                failure = str(exc)
                device.close()
        return False

    def set_paused(self, paused):
        """Set the pause state and wake the worker to process it."""
        with self.state_changed:
            self.paused = paused
            self.state_changed.notify_all()

    def cancel(self):
        """Request cancellation and wake any interrupted wait."""
        with self.state_changed:
            self.cancelled.set()
            self.state_changed.notify_all()

    def interrupted(self):
        """Report whether the current sweep should stop for pause or cancellation."""
        with self.state_changed:
            return self.paused or self.cancelled.is_set()

    def _wait(self, seconds):
        """Wait for the given delay or for the acquisition state to change."""
        with self.state_changed:
            return self.state_changed.wait_for(
                self.interrupted, timeout=min(TIMEOUT_MAX, max(0, seconds)),
            )

    def _wait_until_resumed(self):
        """Block a paused worker until it resumes or is cancelled."""
        with self.state_changed:
            self.state_changed.wait_for(lambda: not self.paused or self.cancelled.is_set())

    def _connect_instruments(self, stack):
        """Open and verify instruments with checked channels or stop on cancellation."""
        scans = []
        presence = {}
        unavailable = []
        for instrument in self.acquisition.instruments:
            channels = scanned_channels(instrument)
            if not channels:
                continue
            if self.cancelled.is_set():
                return None
            try:
                device = scan_device(instrument)
                stack.callback(device.close)
                if not self._verify_connection(device, instrument):
                    return None
            except Exception as exc:
                presence[instrument.port] = False
                detail = f"{instrument.model} ({instrument.port}): {exc}"
                if instrument.port.upper().startswith("ASRL"):
                    detail += "\n" + tr("Check that the RS-232 settings in Device Setup match the instrument.")
                unavailable.append(detail)
                continue
            presence[instrument.port] = True
            scans.append((device, channels))

        if self.cancelled.is_set():
            return None
        self.presence_checked.emit(presence)
        if unavailable:
            raise ValueError(
                tr("Could not verify the instruments for the checked channels:") + "\n"
                + "\n".join(unavailable) + "\n\n"
                + tr("Reconnect them and click Detect in Device Setup, "
                     "or uncheck their channels in Sensors.")
            )
        return scans

    def _read_sweep(self, scans):
        """Collect one reading per checked channel and apply its saved coefficients."""
        values = []
        for device, channels in scans:
            if self.interrupted():
                return None
            device.start_scan()
            readings = device.read_scan(len(channels), self.interrupted)
            if readings is None:
                return None
            for channel, value in zip(channels, readings):
                if channel.scale:
                    a, b, c = map(float, channel.coefficients)
                    value = (a * value + b) * value + c
                values.append(value)
        return values

    def _record_sweeps(self, scans, recorder):
        """Record complete sweeps until the deadline or cancellation, allowing pauses."""
        deadline = monotonic() + self.duration
        first_reading_at = None
        while not self.cancelled.is_set() and monotonic() < deadline:
            if self.paused:
                for device, _ in scans:
                    device.pause_scan()
                paused_at = monotonic()
                self._wait_until_resumed()
                deadline += monotonic() - paused_at
                continue
            started = monotonic()
            timestamp = datetime.now()
            values = self._read_sweep(scans)
            if values is None or self.interrupted():
                continue
            if first_reading_at is None:
                first_reading_at = started
            minutes = (started - first_reading_at) / 60
            recorder.write(timestamp, minutes, values)
            self.readings_ready.emit(AcquisitionSample(timestamp, minutes, values))
            self._wait(min(started + self.interval, deadline) - monotonic())

    def run(self):
        """Verify and configure the instruments, then record and emit each complete sweep."""
        try:
            start_at = monotonic() + self.delay
            with ExitStack() as stack:
                scans = self._connect_instruments(stack)
                if scans is None:
                    return

                while not self.cancelled.is_set() and monotonic() < start_at:
                    self._wait_until_resumed()
                    self._wait(start_at - monotonic())
                self._wait_until_resumed()
                for device, channels in scans:
                    if self.cancelled.is_set():
                        return
                    stack.callback(device.stop_scan)
                    try:
                        device.prepare_scan(channels)
                    except Exception as exc:
                        raise ValueError(tr("Could not configure {port}: {error}",
                                            port=device.resource_name, error=exc)) from exc
                if self.cancelled.is_set():
                    return
                recorder = stack.enter_context(AcquisitionRecorder(
                    self.path, self.acquisition.instruments, self.acquisition.columns,
                    self.decimal, self.replace_existing,
                ))
                self._record_sweeps(scans, recorder)
            self.recording_completed.emit(str(self.path))
        except RecordingError as exc:
            self.recording_failed.emit(str(exc))
        except Exception as exc:
            if not self.cancelled.is_set():
                self.failed.emit(str(exc))

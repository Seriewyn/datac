"""Run and record an acquisition independently of the Qt tab that controls it."""

from contextlib import ExitStack
from datetime import datetime, timedelta
from math import isfinite
from threading import Condition, Event, Lock, TIMEOUT_MAX
from time import monotonic

from PySide6.QtCore import QSettings, QThread, Signal
from pyvisa import VisaIOError

from acquisition.files import alarm_code, AcquisitionRecorder, AcquisitionSample, RecordingError, scanned_channels
from acquisition.scaling import parse_scaling
from instruments.drivers import scan_device
from instruments.serial_probe import SerialGuess
from instruments.simulator import SimulatedScanner
from localization import tr


READINGS_INTERVAL = 0.05
MAX_READINGS_BATCH = 256


class ScanWorker(QThread):
    """Configure instruments and acquire sweeps on a worker thread."""
    readings_ready = Signal()
    recording_completed = Signal(str)
    failed = Signal(str)
    recording_failed = Signal(str)
    presence_checked = Signal(dict)
    serial_choice_requested = Signal(str, str, str, str, str)
    detected_serial_settings_accepted = Signal(str, object)

    def __init__(self, acquisition, delay, interval, duration, path, replace_existing, parent=None,
                 *, simulate=0, continuation=None, alarms_enabled=False):
        """Store timing, destination and cancellation state for the acquisition."""
        super().__init__(parent)
        self.acquisition = acquisition
        self.alarms_enabled = alarms_enabled
        self.delay = delay
        self.interval = interval
        self.duration = duration
        self.path = path
        self.replace_existing = replace_existing
        self.simulate = simulate
        self.continuation = continuation
        self.cancelled = Event()
        self._readings_lock = Lock()
        self._pending_readings = []
        self.state_changed = Condition()
        self.paused = False
        self.serial_choice = None
        self.scaling_functions = {}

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
        simulated_devices = {device.resource_name: device for device in SimulatedScanner.connected(self.simulate)}
        for instrument in self.acquisition.instruments:
            channels = scanned_channels(instrument)
            if not channels:
                continue
            if self.cancelled.is_set():
                return None
            try:
                if self.simulate:
                    device = simulated_devices.get(instrument.port)
                    if device is None:
                        raise ValueError(tr("This instrument is unavailable in simulation mode."))
                else:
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

    def _read_sweep(self, scans, started):
        """Collect one reading per checked channel and apply its saved coefficients."""
        values = []
        offsets = [] if self.acquisition.channel_timestamps else None
        for device, channels in scans:
            if self.interrupted():
                return None
            scan_started = monotonic() if offsets is not None else started
            device.start_scan()
            result = device.read_scan(len(channels), self.interrupted)
            if result is None:
                return None
            readings, channel_offsets = result
            if offsets is not None:
                offsets.extend(scan_started - started + offset for offset in channel_offsets)
            for channel, value in zip(channels, readings):
                if channel.scale and isfinite(value):
                    if channel.custom_formula:
                        source = channel.custom_formula
                        try:
                            if source not in self.scaling_functions:
                                self.scaling_functions[source] = parse_scaling(source)[1]
                            value = self.scaling_functions[source](value)
                        except (ArithmeticError, ValueError) as exc:
                            raise ValueError(tr("Invalid custom formula on channel {channel}: {error}",
                                                channel=channel.spec.number, error=exc)) from exc
                    else:
                        a, b, c = map(float, channel.coefficients)
                        value = (c * value + b) * value + a
                values.append(value)
        return values, offsets

    def take_readings(self):
        """Drain recorded samples after a coalesced notification."""
        with self._readings_lock:
            samples = self._pending_readings
            self._pending_readings = []
        return samples

    def _publish_readings(self, samples):
        with self._readings_lock:
            notify = not self._pending_readings
            self._pending_readings.extend(samples)
        if notify:
            self.readings_ready.emit()

    def _record_sweeps(self, scans, recorder):
        """Record complete sweeps until the deadline or cancellation, allowing pauses."""
        deadline = monotonic() + self.duration
        interval = max(self.interval, max((device.MIN_SCAN_INTERVAL for device, _ in scans), default=0))
        first_reading_at = None
        elapsed_offset = 0.0
        next_publish = monotonic()
        pending = []
        after_pause = self.continuation is not None

        def publish():
            if pending:
                self._publish_readings(pending)
                pending.clear()

        channels = [channel for _, channels in scans for channel in channels]
        check_alarms = self.alarms_enabled or self.acquisition.export_alarms
        limits = [channel.alarm_limits() for channel in channels] if check_alarms else []
        stop_rows = [row for row, channel in enumerate(channels)
                     if self.alarms_enabled and channel.alarm_stop]
        try:
            while not self.cancelled.is_set() and monotonic() < deadline:
                if self.paused:
                    publish()
                    for device, _ in scans:
                        device.pause_scan()
                    paused_at = monotonic()
                    self._wait_until_resumed()
                    deadline += monotonic() - paused_at
                    after_pause = after_pause or first_reading_at is not None
                    continue
                started = monotonic()
                timestamp = datetime.now()
                sweep = self._read_sweep(scans, started)
                if sweep is None or self.interrupted():
                    continue
                values, offsets = sweep
                measured_at = started
                if offsets is not None:
                    first_offset = offsets[0]
                    timestamp += timedelta(seconds=first_offset)
                    measured_at += first_offset
                    offsets = [offset - first_offset for offset in offsets]
                if first_reading_at is None:
                    first_reading_at = measured_at
                    if self.continuation:
                        gap = (timestamp - self.continuation.timestamp).total_seconds()
                        elapsed_offset = self.continuation.minutes + max(gap, 0.001) / 60
                minutes = elapsed_offset + (measured_at - first_reading_at) / 60
                codes = [alarm_code(value, *limit) for value, limit in zip(values, limits)] if check_alarms else None
                recorder.write(timestamp, minutes, values, codes if self.acquisition.export_alarms else None,
                               channel_offsets=offsets)
                pending.append(AcquisitionSample(timestamp, minutes, values, codes, after_pause, offsets))
                after_pause = False
                if any(codes[row] for row in stop_rows):
                    break
                recorded_at = monotonic()
                if recorded_at >= next_publish or len(pending) >= MAX_READINGS_BATCH:
                    publish()
                    next_publish = recorded_at + READINGS_INTERVAL
                self._wait(min(started + interval, deadline) - recorded_at)
        finally:
            publish()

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
                        device.prepare_scan(channels, timestamps=self.acquisition.channel_timestamps)
                    except Exception as exc:
                        raise ValueError(tr("Could not configure {port}: {error}",
                                            port=device.resource_name, error=exc)) from exc
                if self.cancelled.is_set():
                    return
                recorder = stack.enter_context(AcquisitionRecorder(
                    self.path, self.acquisition.instruments, self.acquisition.columns,
                    self.replace_existing, continuation=self.continuation,
                    export_alarms=self.acquisition.export_alarms,
                    channel_timestamps=self.acquisition.channel_timestamps,
                ))
                self._record_sweeps(scans, recorder)
            self.recording_completed.emit(str(self.path))
        except RecordingError as exc:
            self.recording_failed.emit(str(exc))
        except Exception as exc:
            if not self.cancelled.is_set():
                self.failed.emit(str(exc))

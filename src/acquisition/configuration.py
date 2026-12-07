"""CSV format shared by the Device Setup and Sensors tabs."""

import csv
from dataclasses import dataclass, field
from io import StringIO
from math import isfinite
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile

from instruments.drivers import Agilent34970A, ChannelSpec, VisaDevice, device_class_for_model

from acquisition.scaling import parse_scaling
from localization import tr

LEGACY_DEVICE_HEADER = ("Device", "Port", "Baudrate", "Data Bits", "Parity", "Stop bits")
DEVICE_HEADER = (*LEGACY_DEVICE_HEADER, "Flow control")
SERIAL_FIELDS = ("baudrate", "data_bits", "parity", "stop_bits", "flow_control")
POLYNOMIAL_CHANNEL_HEADER = (
    "Port", "Channel", "Module", "Name", "Scan",
    "Function", "Range", "Unit", "Scale", "a", "b", "c",
)
CHANNEL_HEADER = (*POLYNOMIAL_CHANNEL_HEADER, "Custom formula")
ALARM_COLUMNS = ("Alarm minimum", "Alarm maximum")
ALARM_ACTION_COLUMNS = ("Alarm beep", "Alarm email", "Alarm stop")
ALARM_STATUS_HEADER = "Alarm"
ALARM_STATUS_MARKER = ("DATAC alarm status columns",)
LEGACY_CHANNEL_HEADER = (*POLYNOMIAL_CHANNEL_HEADER[:3], "Functions", *POLYNOMIAL_CHANNEL_HEADER[3:])
CSV_DATA_COLUMNS = ("Date", "Time (s)")
XLSX_DATA_COLUMNS = ("Date", "Time (min)")
DATA_SECONDS_PER_UNIT = {
    CSV_DATA_COLUMNS: 1,
    XLSX_DATA_COLUMNS: 60,
    ("Absolute time", "Relative time (min)"): 60,
}
DATA_HEADERS = tuple(DATA_SECONDS_PER_UNIT)

def measurement_ranges(function: str, spec: ChannelSpec | None = None) -> tuple[str, ...]:
    """Return the range choices for the instrument model and plug-in module of a channel."""
    driver = device_class_for_model(spec.instrument_model) if spec is not None else Agilent34970A
    return driver.measurement_ranges(function, spec.module if spec is not None else "")


@dataclass
class ChannelSettings:
    """Store scan selection, measurement function, range and scaling for one channel."""
    spec: ChannelSpec
    name: str
    scan: bool
    function: str
    measurement_range: str
    unit: str
    scale: bool
    coefficients: tuple[str, str, str]
    custom_formula: str = ""
    alarm_minimum: str = ""
    alarm_maximum: str = ""
    alarm_beep: bool = False
    alarm_email: bool = False
    alarm_stop: bool = False

    def alarm_limits(self) -> tuple[float | None, float | None]:
        """Parse optional limits in the units of the scaled reading."""
        try:
            minimum, maximum = (float(value) if value else None
                                for value in (self.alarm_minimum, self.alarm_maximum))
            if any(value is not None and not isfinite(value) for value in (minimum, maximum)):
                raise ValueError
        except ValueError as exc:
            raise ValueError(tr("Invalid alarm threshold on channel {channel}.", channel=self.spec.number)) from exc
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError(tr("Alarm minimum exceeds maximum on channel {channel}.", channel=self.spec.number))
        return minimum, maximum

    def validate(self) -> None:
        """Reject functions, ranges and coefficients that this channel configuration cannot use."""
        channel = self.spec.number
        if channel < 1 or self.function not in self.spec.functions:
            raise ValueError(tr("Invalid channel or function for channel {channel}.", channel=channel))
        if self.measurement_range not in measurement_ranges(self.function, self.spec):
            raise ValueError(tr("Invalid range for channel {channel}.", channel=channel))
        for value in self.coefficients:
            try:
                valid = isfinite(float(value))
            except ValueError:
                valid = False
            if not valid:
                raise ValueError(tr("Channel {channel} requires numeric coefficients with a decimal point.", channel=channel))
        self.alarm_limits()
        if self.custom_formula:
            try:
                parse_scaling(self.custom_formula)
            except ValueError as exc:
                raise ValueError(tr("Invalid custom formula on channel {channel}: {error}",
                                    channel=channel, error=exc)) from exc


@dataclass
class InstrumentSettings:
    """Store the instrument identity, connection, display name and configured channels."""
    model: str
    port: str
    serial: dict[str, str]
    idn: str = ""
    channels: list[ChannelSettings] = field(default_factory=list)
    name: str = ""
    default_name: str = ""


def configuration_rows(instruments: list[InstrumentSettings]):
    """Yield the portable English configuration section of a DATAC file."""
    yield ("Datac",)
    yield (*DEVICE_HEADER, "IDN", "Instrument name")
    for device in instruments:
        serial = tuple(device.serial.get(key, "") for key in SERIAL_FIELDS)
        yield (device.model, device.port, *serial, device.idn, device.name)

    yield ()
    yield ("Channels",)
    has_custom_formulas = any(ch.custom_formula for device in instruments for ch in device.channels)
    has_alarms = any(ch.alarm_minimum or ch.alarm_maximum for device in instruments for ch in device.channels)
    has_actions = any(ch.alarm_beep or ch.alarm_email or ch.alarm_stop
                      for device in instruments for ch in device.channels)
    header = CHANNEL_HEADER if has_custom_formulas else POLYNOMIAL_CHANNEL_HEADER
    yield (*header, *(ALARM_COLUMNS if has_alarms or has_actions else ()),
           *(ALARM_ACTION_COLUMNS if has_actions else ()))
    for device in instruments:
        for ch in device.channels:
            ch.validate()
            yield (
                device.port, ch.spec.number, ch.spec.module,
                ch.name, int(ch.scan), ch.function, ch.measurement_range, ch.unit,
                int(ch.scale), *ch.coefficients,
                *((ch.custom_formula,) if has_custom_formulas else ()),
                *((ch.alarm_minimum, ch.alarm_maximum) if has_alarms or has_actions else ()),
                *((int(ch.alarm_beep), int(ch.alarm_email), int(ch.alarm_stop)) if has_actions else ()),
            )


def write_configuration(filename: str, instruments: list[InstrumentSettings]) -> None:
    """Save the configuration to CSV using an atomic Qt file commit."""
    stream = StringIO(newline="")
    csv.writer(stream).writerows(configuration_rows(instruments))
    save_text_atomically(filename, stream.getvalue())


def save_text_atomically(filename: str | Path, source: str) -> None:
    """Replace a text file only after Qt has written its full UTF-8 contents."""
    destination = QSaveFile(str(filename))
    data = source.encode("utf-8")
    if not destination.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(destination.errorString())
    if destination.write(data) != len(data):
        destination.cancelWriting()
        raise OSError(destination.errorString())
    if not destination.commit():
        raise OSError(destination.errorString())


def read_configuration(filename: str) -> tuple[list[InstrumentSettings], bool]:
    """Open a DATAC configuration file and decode its instruments and channels."""
    with Path(filename).open(encoding="utf-8-sig", newline="") as source:
        return read_configuration_stream(source)


def read_configuration_stream(source):
    """Read current and legacy configuration rows from a CSV-compatible stream."""
    reader = csv.reader(source, strict=True)
    if next(reader, None) != ["Datac"]:
        raise ValueError(tr("Expected a Datac configuration file."))
    header = next(reader, ())
    fields = tuple(header)
    has_name = fields[-2:] == ("IDN", "Instrument name")
    if has_name:
        fields = fields[:-1]
    if fields and fields[-1] == "IDN":
        fields = fields[:-1]
    if fields not in (LEGACY_DEVICE_HEADER, DEVICE_HEADER):
        raise ValueError(tr("Invalid device header."))

    instruments: dict[str, InstrumentSettings] = {}
    has_channels = False
    for row in reader:
        if not row:
            continue
        if row == ["Channels"]:
            has_channels = True
            break
        if len(row) != len(header):
            raise ValueError(tr("Invalid device row at line {line}.", line=reader.line_num))
        model, port, *settings = row
        name = settings.pop().strip() if has_name else ""
        idn = settings.pop() if has_name or header[-1] == "IDN" else ""
        if not model or not port or port in instruments:
            raise ValueError(tr("Missing or duplicate device at line {line}.", line=reader.line_num))
        instruments[port] = InstrumentSettings(
            model, port, dict(zip(SERIAL_FIELDS, settings)),
            idn, name=name,
        )

    if not instruments:
        raise ValueError(tr("The configuration contains no instruments."))
    if has_channels:
        channel_header = tuple(next(reader, ()))
        has_actions = channel_header[-3:] == ALARM_ACTION_COLUMNS
        base_header = channel_header[:-3] if has_actions else channel_header
        has_alarms = base_header[-2:] == ALARM_COLUMNS
        if has_alarms:
            base_header = base_header[:-2]
        if base_header not in (CHANNEL_HEADER, POLYNOMIAL_CHANNEL_HEADER, LEGACY_CHANNEL_HEADER):
            raise ValueError(tr("Invalid channel header."))
        seen: set[tuple[str, int]] = set()
        for row in reader:
            if not row:
                continue
            if tuple(row[:2]) in DATA_HEADERS or tuple(row) == ALARM_STATUS_MARKER:
                break
            if len(row) != len(channel_header):
                raise ValueError(tr("Invalid channel row at line {line}.", line=reader.line_num))
            beep, email, stop = row[-3:] if has_actions else ("0", "0", "0")
            if has_actions:
                del row[-3:]
            if any(value not in ("0", "1") for value in (beep, email, stop)):
                raise ValueError(tr("Invalid alarm actions."))
            minimum, maximum = row[-2:] if has_alarms else ("", "")
            if has_alarms:
                del row[-2:]
            saved_functions = row.pop(3) if base_header == LEGACY_CHANNEL_HEADER else None
            formula = row.pop() if base_header == CHANNEL_HEADER else ""
            port, number, module, name, scan, function, measure_range, unit, scale, a, b, c = row
            address = int(number)
            if (port not in instruments or (port, address) in seen
                    or scan not in ("0", "1") or scale not in ("0", "1")):
                raise ValueError(tr("Invalid or duplicate channel at line {line}.", line=reader.line_num))
            model = instruments[port].model
            driver = device_class_for_model(model)
            functions = driver.channel_functions(address, module)
            if driver is not VisaDevice:
                if function == "Temperature":
                    function = "Thermocouple"
                if measure_range == "Auto" and function in ("Thermocouple", "Digital Input", "Totalizer"):
                    measure_range = driver.measurement_ranges(function, module)[0]
            if not functions:
                functions = tuple(saved_functions.split("|")) if saved_functions else (function,)
                if driver is not VisaDevice and "Temperature" in functions:
                    functions = tuple("Thermocouple" if choice == "Temperature" else choice
                                      for choice in functions)
            settings = ChannelSettings(
                ChannelSpec(address, functions, module, model),
                name, scan == "1", function, measure_range, unit, scale == "1", (a, b, c), formula, minimum, maximum, beep == "1", email == "1", stop == "1",
            )
            settings.validate()
            instruments[port].channels.append(settings)
            seen.add((port, address))

    return list(instruments.values()), has_channels

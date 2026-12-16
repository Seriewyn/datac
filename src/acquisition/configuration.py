"""CSV format shared by the Device Setup and Sensors tabs."""

import csv
from dataclasses import dataclass, field
from io import StringIO
from math import isfinite
from pathlib import Path
import re

from PySide6.QtCore import QIODevice, QSaveFile

from instruments.drivers import Agilent34970A, ChannelSpec, IDN, VisaDevice, device_class_for_model

from acquisition.scaling import parse_scaling
from localization import tr

CSV_SEPARATOR = ";"


DEVICE_HEADER = (
    "Device", "Port", "Baudrate", "Data Bits", "Parity", "Stop bits", "Flow control",
    "IDN", "Serial number", "Instrument name",
)
SERIAL_FIELDS = ("baudrate", "data_bits", "parity", "stop_bits", "flow_control")
CHANNEL_HEADER = (
    "Channel", "Module", "Name", "Scan",
    "Function", "Range", "Unit", "Scale", "a", "b", "c", "Custom formula",
)
ALARM_COLUMNS = ("Alarm minimum", "Alarm maximum")
ALARM_ACTION_COLUMNS = ("Alarm beep", "Alarm email", "Alarm stop")
ALARM_STATUS_HEADER = "Alarm"
ALARM_STATUS_MARKER = ("DATAC alarm status columns",)
CHANNEL_FIELDS = (*CHANNEL_HEADER, *ALARM_COLUMNS, *ALARM_ACTION_COLUMNS)
CSV_DATA_COLUMNS = ("Date", "Time (s)")
XLSX_DATA_COLUMNS = ("Date", "Time (min)")
DATA_SECONDS_PER_UNIT = {
    CSV_DATA_COLUMNS: 1,
    XLSX_DATA_COLUMNS: 60,
    ("Absolute time", "Relative time (min)"): 60,
}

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


def configuration_rows(instruments: list[InstrumentSettings], *, export_alarms=False):
    """Yield the portable English configuration section of a DATAC file."""
    if len(instruments) != 1:
        raise ValueError(tr("An acquisition file must contain one instrument."))
    yield ("Datac",)
    yield DEVICE_HEADER
    for device in instruments:
        serial = tuple(device.serial.get(key, "") for key in SERIAL_FIELDS)
        identity = IDN.parse(device.idn)
        idn = " ".join(value for value in (identity.manufacturer, identity.model,
                                           identity.serial, identity.firmware) if value)
        yield (device.model, device.port, *serial, idn, identity.serial, device.name)

    yield ()
    yield ("Channels",)
    channel_columns = []
    for device in instruments:
        for ch in device.channels:
            ch.validate()
            channel_columns.append((
                ch.spec.number, ch.spec.module,
                ch.name, int(ch.scan), ch.function, ch.measurement_range, ch.unit,
                int(ch.scale), *ch.coefficients, ch.custom_formula,
                ch.alarm_minimum, ch.alarm_maximum,
                int(ch.alarm_beep), int(ch.alarm_email), int(ch.alarm_stop),
            ))
    yield from zip(CHANNEL_FIELDS, *channel_columns)
    yield (*ALARM_STATUS_MARKER, int(export_alarms))


def write_configuration(filename: str, instruments: list[InstrumentSettings]) -> None:
    """Save the configuration to CSV using an atomic Qt file commit."""
    stream = StringIO(newline="")
    csv.writer(stream, delimiter=CSV_SEPARATOR).writerows(configuration_rows(instruments))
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


def csv_separator(source):
    """Identify the separator from the fixed DATAC device header."""
    position = source.tell()
    source.readline()
    header = source.readline()
    source.seek(position)
    return CSV_SEPARATOR if header.startswith("Device;Port;") else ","


def read_configuration_stream(source):
    """Read current and legacy configuration rows from a CSV-compatible stream."""
    reader = csv.reader(source, delimiter=csv_separator(source), strict=True)
    if next(reader, None) != ["Datac"]:
        raise ValueError(tr("Expected a Datac configuration file."))
    if tuple(next(reader, ())) != DEVICE_HEADER:
        raise ValueError(tr("Invalid device header."))

    instruments: dict[str, InstrumentSettings] = {}
    has_channels = False
    for row in reader:
        if not row:
            continue
        if row == ["Channels"]:
            has_channels = True
            break
        if len(row) != len(DEVICE_HEADER):
            raise ValueError(tr("Invalid device row at line {line}.", line=reader.line_num))
        model, port, *settings, idn, serial_number, name = row
        if idn:
            # Recover the structured VISA identity using the separately stored model and serial.
            match = re.search(rf"(?<!\S){re.escape(model)}(?!\S)", idn, re.IGNORECASE)
            if match:
                manufacturer = idn[:match.start()].strip()
                firmware = idn[match.end():].strip().removeprefix(serial_number).lstrip()
                idn = ",".join((manufacturer, match.group(), serial_number, firmware))
        if not model or not port or port in instruments:
            raise ValueError(tr("Missing or duplicate device at line {line}.", line=reader.line_num))
        instruments[port] = InstrumentSettings(
            model, port, dict(zip(SERIAL_FIELDS, settings)),
            idn, name=name.strip(),
        )

    if not instruments:
        raise ValueError(tr("The configuration contains no instruments."))
    if len(instruments) != 1:
        raise ValueError(tr("An acquisition file must contain one instrument."))
    port, instrument = next(iter(instruments.items()))
    if has_channels:
        field_rows = [next(reader, []) for _ in CHANNEL_FIELDS]
        if tuple(row[0] if row else "" for row in field_rows) != CHANNEL_FIELDS:
            raise ValueError(tr("Invalid channel header."))
        width = len(field_rows[0])
        if any(len(row) != width for row in field_rows):
            raise ValueError(tr("Invalid channel row at line {line}.", line=reader.line_num))
        seen: set[tuple[str, int]] = set()
        for column in zip(*(row[1:] for row in field_rows)):
            (number, module, name, scan, function, measure_range, unit, scale, a, b, c,
             formula, minimum, maximum, beep, email, stop) = column
            if any(value not in ("0", "1") for value in (beep, email, stop)):
                raise ValueError(tr("Invalid alarm actions."))
            address = int(number)
            if ((port, address) in seen
                    or scan not in ("0", "1") or scale not in ("0", "1")):
                raise ValueError(tr("Invalid or duplicate channel at line {line}.", line=reader.line_num))
            model = instrument.model
            driver = device_class_for_model(model)
            functions = driver.channel_functions(address, module)
            if driver is not VisaDevice:
                if function == "Temperature" and function not in functions:
                    function = "Thermocouple"
                if measure_range == "Auto" and function in ("Thermocouple", "Digital Input", "Totalizer"):
                    measure_range = driver.measurement_ranges(function, module)[0]
            if not functions:
                functions = (function,)
            settings = ChannelSettings(
                ChannelSpec(address, functions, module, model),
                name, scan == "1", function, measure_range, unit, scale == "1", (a, b, c), formula, minimum, maximum, beep == "1", email == "1", stop == "1",
            )
            settings.validate()
            instrument.channels.append(settings)
            seen.add((port, address))

    return list(instruments.values()), has_channels

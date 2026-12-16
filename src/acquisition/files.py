"""Acquisition filename expansion and durable measurement recording."""

import csv
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
import errno
from io import StringIO, TextIOWrapper
from math import isfinite
import os
from pathlib import Path
import re
from shutil import copyfileobj
from stat import S_ISREG
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QLockFile

from acquisition.configuration import (
    ALARM_STATUS_HEADER, ALARM_STATUS_MARKER, CSV_DATA_COLUMNS, DATA_SECONDS_PER_UNIT, XLSX_DATA_COLUMNS, InstrumentSettings,
    CSV_SEPARATOR, configuration_rows, csv_separator, read_configuration_stream,
)
from localization import tr
from instruments.drivers import IDN


LEGACY_DEFAULT_TEMPLATE = "acquisition_%A%M%d-%h-%m-%s"
DEFAULT_TEMPLATE = "%A%M%d-%h-%m-%s_data"
MULTI_FOLDER_KEY = "acquisition/multi_folder_template"
MULTI_FILENAME_KEY = "acquisition/multi_filename_template"
DEFAULT_MULTI_FOLDER = "%A%M%d-%h-%m-%s_acquisition"
DEFAULT_MULTI_FILENAME = "%c_data"
CHANNEL_TIMESTAMPS_KEY = "acquisition/channel_timestamps"
CHANNEL_DATE_MARKER = ("DATAC per-channel timestamps",)
LAST_ACQUISITION_KEY = "acquisition/last_completed_acquisition"
EXPORT_TIMESTAMP_FORMAT = "%Y%m%d-%H-%M-%S"
DATE_CODES = {"d": "%d", "M": "%m", "A": "%Y", "a": "%y",
              "h": "%H", "m": "%M", "s": "%S"}
ABSOLUTE_TIME_FORMAT = "%d/%m/%Y %H:%M:%S.%f"


@dataclass
class AcquisitionSample:
    """One scan sweep with absolute time, elapsed minutes and readings in channel order."""
    timestamp: datetime
    minutes: float
    values: list[float]
    alarm_codes: list[int] | None = None
    after_pause: bool = False
    channel_offsets: list[float] | None = None  # Seconds relative to the first reading.


@dataclass
class AcquisitionData:
    """Saved instrument configuration and optional measurement data with source-file metadata."""
    instruments: list[InstrumentSettings]
    has_channels: bool = True
    columns: tuple[str, ...] | None = None
    samples: list[AcquisitionSample] = field(default_factory=list)
    source: Path | None = None
    source_rows: int = 0
    source_stamp: tuple[int, ...] | None = None
    source_seconds_per_unit: int = 1
    export_alarms: bool = False
    delimiter: str = CSV_SEPARATOR
    channel_timestamps: bool = False

    def set_source(self, path, *, seconds_per_unit):
        self.source = Path(path).absolute()
        self.source_rows = len(self.samples)
        self.source_seconds_per_unit = seconds_per_unit
        try:
            self.source_stamp = file_stamp(self.source.stat())
        except OSError:
            self.source_stamp = None


def file_stamp(stat):
    """Identify the file version that the current acquisition came from."""
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def remember_completed_acquisition(settings, recordings):
    """Replace the remembered files with those from a single acquisition."""
    settings.setValue(LAST_ACQUISITION_KEY, {
        recording.instruments[0].port: [str(recording.source), *map(str, recording.source_stamp)]
        for recording in recordings if recording.samples and recording.source_stamp is not None
    })


def last_completed_recording(saved, displayed):
    """Retrieve the remembered recording, reusing the displayed data when it matches."""
    if len(saved) != 5:
        return None
    filename, *stamp = saved
    path = Path(filename)
    try:
        stat = path.stat()
        current_stamp = file_stamp(stat)
        if not S_ISREG(stat.st_mode) or list(map(str, current_stamp)) != stamp:
            return None
        if displayed is not None and displayed.source == path and displayed.source_stamp == current_stamp:
            return displayed
        recording = read_acquisition(path)
        if recording.source_stamp == current_stamp:
            return recording
    except (OSError, ValueError, csv.Error):
        return None
    return None


@dataclass(frozen=True)
class RecordingContinuation:
    """Carry the on-disk format and the last recorded time into the scan worker."""
    stamp: tuple[int, ...]
    seconds_per_unit: int
    timestamp: datetime
    minutes: float
    export_alarms: bool = False
    delimiter: str = CSV_SEPARATOR
    channel_timestamps: bool = False

    @classmethod
    def from_acquisition(cls, recorded):
        if (recorded is None or recorded.source_stamp is None or not recorded.samples
                or recorded.source_rows != len(recorded.samples) or recorded.source is None):
            return None
        try:
            stat = recorded.source.stat()
        except OSError:
            return None
        if not S_ISREG(stat.st_mode) or file_stamp(stat) != recorded.source_stamp:
            return None
        last = recorded.samples[-1]
        return cls(recorded.source_stamp, recorded.source_seconds_per_unit,
                   last.timestamp, last.minutes, recorded.export_alarms, recorded.delimiter,
                   recorded.channel_timestamps)


def acquisition_template(settings):
    """Return the configured filename template, migrating the previous built-in default."""
    template = settings.value("acquisition/filename_template", DEFAULT_TEMPLATE, type=str)
    return DEFAULT_TEMPLATE if template == LEGACY_DEFAULT_TEMPLATE else template


def migrate_multi_templates(settings):
    """Update the previous built-in templates once and retain custom values."""
    key = "acquisition/multi_templates_migrated"
    if settings.value(key, False, type=bool):
        return
    for template_key, previous, current in (
        (MULTI_FOLDER_KEY, "%A%M%d-%h-%m-%s", DEFAULT_MULTI_FOLDER),
        (MULTI_FILENAME_KEY, "%A%M%d-%h-%m-%s_%c_data", DEFAULT_MULTI_FILENAME),
    ):
        if settings.value(template_key, "", type=str) == previous:
            settings.setValue(template_key, current)
    settings.setValue(key, True)


def acquisition_name(template, timestamp, instrument_name=None):
    """Expand date codes and the optional instrument name in a path component."""
    template = template.strip()
    if not template or "/" in template or "\\" in template:
        raise ValueError(tr("Enter a filename without a directory."))

    def expand(match):
        """Expand one percent escape or report an unknown date code."""
        code = match.group(1)
        if code == "%":
            return "%"
        if code == "c" and instrument_name is not None:
            safe_name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", instrument_name).strip(" .")
            return safe_name or "instrument"
        if code not in DATE_CODES:
            raise ValueError(tr("Unknown naming code: {code}", code=match.group()))
        return timestamp.strftime(DATE_CODES[code])

    name = re.sub(r"%(.|$)", expand, template)
    if os.name == "nt":
        name = name.replace(":", "-")
    if not name or name in (".", "..") or any(ord(char) < 32 or char in '<>"|?*' for char in name):
        raise ValueError(tr("Use a valid filename."))
    return name


def acquisition_filename(template, file_format, timestamp, instrument_name=None):
    """Expand the filename and apply the selected format extension."""
    name = acquisition_name(template, timestamp, instrument_name)
    suffix = Path(name).suffix.lower()
    if suffix in (".csv", ".xlsx"):
        name = name[:-len(suffix)]
    if not name or name in (".", "..") or any(ord(char) < 32 or char in '<>"|?*' for char in name):
        raise ValueError(tr("Use a valid filename."))
    return f"{name}.{file_format}"


def acquisition_export_filename(source: Path | None, suffix: str) -> str:
    """Derive the export filename from the acquisition stem or the current timestamp."""
    if source is None:
        stem = datetime.now().strftime(EXPORT_TIMESTAMP_FORMAT)
    else:
        stem = source.stem.removesuffix("_data") or source.stem
    return f"{stem}_{suffix}"


def instrument_display_name(instrument):
    """Choose the user name, the generated alias, or the serial number."""
    identity = IDN.parse(instrument.idn)
    serial = identity.serial.strip() if identity.serial_number else ""
    return instrument.name or instrument.default_name or serial or instrument.port


def channel_display_name(instrument_name, number, name):
    """Return the configured label or a label built from the instrument and channel number."""
    return name.strip() or f"{instrument_name} - {number}"


def scanned_channels(instrument):
    """Return checked channels in ascending channel order."""
    return sorted(
        (channel for channel in instrument.channels if channel.scan),
        key=lambda channel: channel.spec.number,
    )


def acquisition_columns(instruments):
    """Build measurement headers from the scanned channel labels and units."""
    columns = []
    for instrument in instruments:
        for channel in scanned_channels(instrument):
            name = channel_display_name(instrument_display_name(instrument), channel.spec.number, channel.name)
            unit = channel.unit.strip()
            columns.append(f"{name} ({unit})" if unit else name)
    return tuple(columns)


def acquisition_snapshot(instruments: list[InstrumentSettings],
                         recorded: AcquisitionData | None) -> AcquisitionData:
    """Save current settings and retain samples only when their scanned channels still match."""
    if recorded is None or recorded.columns is None:
        return AcquisitionData(instruments)

    def scanned_configuration(devices):
        """Compare only instruments and channels that contributed measurements."""
        return [
            replace(device, channels=channels, name=instrument_display_name(device), default_name="",
                    idn="", serial={key: value for key, value in device.serial.items() if value})
            for device in devices if (channels := scanned_channels(device))
        ]

    # Readings are stored in the recorded order, which can differ from the UI selection order.
    remaining = {device.port: device for device in instruments}
    ordered = [remaining.pop(device.port) for device in recorded.instruments if device.port in remaining]
    ordered.extend(remaining.values())
    if scanned_configuration(ordered) != scanned_configuration(recorded.instruments):
        return AcquisitionData(instruments)
    current_by_port = {device.port: device for device in ordered}
    if any(saved.idn and not IDN.parse(current_by_port[saved.port].idn).matches(saved.model, saved.idn)
           for saved in recorded.instruments if scanned_channels(saved)):
        return AcquisitionData(instruments)
    return AcquisitionData(ordered, columns=recorded.columns, samples=recorded.samples,
                           export_alarms=recorded.export_alarms, channel_timestamps=recorded.channel_timestamps)


def _read_acquisition_rows(rows, *, xlsx=False):
    """Parse configuration rows and read the measurement block if it is present."""
    prefix = StringIO(newline="")
    writer = csv.writer(prefix)
    columns = None
    export_alarms = False
    configuration_width = 0
    channel_timestamps = False
    for row in rows:
        if tuple(row[:1]) == ALARM_STATUS_MARKER:
            if len(row) < 2 or str(row[1]) not in ("0", "1"):
                raise ValueError(tr("Invalid alarm status columns."))
            export_alarms = str(row[1]) == "1"
            continue
        if tuple(row) == CHANNEL_DATE_MARKER:
            channel_timestamps = True
            continue
        header = tuple(row[:2])
        if channel_timestamps:
            stride = 3 if export_alarms else 2
            if (not row or len(row) % stride or any(label != "Date" for label in row[::stride])
                    or (export_alarms and any(label != ALARM_STATUS_HEADER for label in row[2::stride]))):
                raise ValueError(tr("Invalid per-channel timestamp columns."))
            columns = tuple(row[1::stride])
            seconds_per_unit = 1
            break
        if header in DATA_SECONDS_PER_UNIT:
            columns = tuple(row[2:])
            if export_alarms:
                if len(columns) % 2 or any(label != ALARM_STATUS_HEADER for label in columns[1::2]):
                    raise ValueError(tr("Invalid alarm status columns."))
                columns = columns[::2]
            seconds_per_unit = DATA_SECONDS_PER_UNIT[header]
            break
        if xlsx and row:
            if row[0] in ("Datac", "Channels") and len(row) == 1:
                configuration_width = 0
            elif not configuration_width:
                configuration_width = len(row)
            elif len(row) < configuration_width:
                # Workbook append can omit trailing empty configuration cells.
                row = (*row, *("" for _ in range(configuration_width - len(row))))
        writer.writerow(row)
    prefix.seek(0)
    instruments, has_channels = read_configuration_stream(prefix)
    data = AcquisitionData(instruments, has_channels, columns, export_alarms=export_alarms,
                           channel_timestamps=channel_timestamps)
    if columns is None:
        return data
    data.source_seconds_per_unit = seconds_per_unit
    channels = [(instrument, channel) for instrument in instruments for channel in scanned_channels(instrument)]
    if len(columns) != len(channels):
        raise ValueError(tr("The acquisition columns do not match the configured channels."))
    for (instrument, channel), label in zip(channels, columns):
        if not instrument.name and not channel.name.strip():
            unit = channel.unit.strip()
            suffix = f" - {channel.spec.number}" + (f" ({unit})" if unit else "")
            if label.endswith(suffix):
                instrument.default_name = label[:-len(suffix)]
    for number, row in enumerate(rows, start=1):
        if not any(value is not None and value != "" for value in row):
            continue
        try:
            offsets = None
            if channel_timestamps:
                if len(row) != len(columns) * stride:
                    raise ValueError()
                dates = [_read_timestamp(value) for value in row[::stride]]
                timestamp = dates[0]
                origin = data.samples[0].timestamp if data.samples else timestamp
                minutes = (timestamp - origin).total_seconds() / 60
                offsets = [(date - timestamp).total_seconds() for date in dates]
                if any(offset < 0 for offset in offsets):
                    raise ValueError()
                readings = row[1::stride]
                raw_codes = row[2::stride] if export_alarms else None
            else:
                if len(row) != len(columns) * (2 if export_alarms else 1) + 2:
                    raise ValueError()
                timestamp = _read_timestamp(row[0])
                elapsed = float(str(row[1]).replace(",", "."))
                if not isfinite(elapsed) or elapsed < 0:
                    raise ValueError()
                minutes = elapsed * (seconds_per_unit / 60)
                readings = row[2::2] if export_alarms else row[2:]
                raw_codes = row[3::2] if export_alarms else None
            values = [float(str(value).replace(",", ".")) if value not in (None, "") else float("nan")
                      for value in readings]
            codes = None
            if raw_codes is not None:
                if any(str(code) not in ("0", "1", "2") for code in raw_codes):
                    raise ValueError()
                codes = [int(code) for code in raw_codes]
            data.samples.append(AcquisitionSample(timestamp, minutes, values, codes, channel_offsets=offsets))
        except (ValueError, TypeError) as exc:
            raise ValueError(tr("Invalid acquisition data row {row}.", row=number)) from exc
    return data


def _read_timestamp(value):
    return value if isinstance(value, datetime) else datetime.strptime(value, ABSOLUTE_TIME_FORMAT)


def read_acquisition(path):
    """Load a DATAC CSV or XLSX file and attach the source path and sample count."""
    path = Path(path)
    stamp = file_stamp(path.stat())
    if path.suffix.casefold() == ".xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ValueError(tr("Reading XLSX files requires openpyxl.")) from exc
        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
            try:
                sheet = workbook["Datac"]
                sheet.reset_dimensions()
                data = _read_acquisition_rows(iter(sheet.values), xlsx=True)
            finally:
                workbook.close()
        except (OSError, ValueError):
            raise
        except Exception as exc:
            raise ValueError(tr("Could not read the XLSX acquisition: {error}", error=exc)) from exc
    else:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            delimiter = csv_separator(stream)
            data = _read_acquisition_rows(csv.reader(stream, delimiter=delimiter, strict=True))
            data.delimiter = delimiter
    data.source = path.absolute()
    data.source_rows = len(data.samples)
    if file_stamp(path.stat()) != stamp:
        raise OSError(tr("The acquisition file changed while it was being read."))
    data.source_stamp = stamp
    return data



def validate_instrument_names(instruments):
    """Reject ambiguous names before recording, saving, or applying a configuration."""
    names = set()
    for instrument in instruments:
        name = instrument_display_name(instrument)
        key = name.casefold()
        if key in names:
            raise ValueError(tr("Instrument name already used: {name}. Choose unique instrument names.", name=name))
        names.add(key)


def read_acquisitions(paths):
    """Read all selected files before checking that their instruments are distinct."""
    recordings = [read_acquisition(path) for path in paths]
    instruments = [instrument for recording in recordings for instrument in recording.instruments]
    validate_instrument_names(instruments)
    ports = {instrument.port for instrument in instruments}
    if len(ports) != len(instruments):
        raise ValueError(tr("The selected files contain the same instrument address more than once."))
    return recordings


def acquisition_parts(recording):
    """Project a legacy multi-instrument file into individual recordings."""
    if len(recording.instruments) == 1:
        return [recording]
    parts = []
    offset = 0
    for instrument in recording.instruments:
        stop = offset + len(scanned_channels(instrument))
        columns = recording.columns[offset:stop] if recording.columns is not None and stop > offset else None
        samples = [
            AcquisitionSample(sample.timestamp, sample.minutes, sample.values[offset:stop],
                              sample.alarm_codes[offset:stop] if sample.alarm_codes is not None else None,
                              sample.after_pause,
                              sample.channel_offsets[offset:stop] if sample.channel_offsets is not None else None)
            for sample in recording.samples
        ] if columns is not None else []
        parts.append(AcquisitionData([instrument], recording.has_channels, columns, samples,
                                     export_alarms=recording.export_alarms, channel_timestamps=recording.channel_timestamps))
        offset = stop
    return parts


def multi_acquisition_paths(settings, directory, file_format, timestamp, instruments, *, folder=None):
    """Reserve a new session directory and generate unique paths for its instruments."""
    template = settings.value(MULTI_FILENAME_KEY, DEFAULT_MULTI_FILENAME, type=str)
    filenames = {}
    used = set()
    for instrument in instruments:
        filename = acquisition_filename(template, file_format, timestamp, instrument_display_name(instrument))
        initial = Path(filename)
        suffix = 2
        while filename.casefold() in used:
            filename = f"{initial.stem}-{suffix}{initial.suffix}"
            suffix += 1
        used.add(filename.casefold())
        filenames[instrument.port] = filename

    if folder is None:
        template = settings.value(MULTI_FOLDER_KEY, DEFAULT_MULTI_FOLDER, type=str)
        name = acquisition_name(template, timestamp)
        directory.mkdir(parents=True, exist_ok=True)
        suffix = 1
        while True:
            folder = directory / (name if suffix == 1 else f"{name}-{suffix}")
            try:
                folder.mkdir()
                break
            except FileExistsError:
                suffix += 1
    return {port: folder / filename for port, filename in filenames.items()}


def alarm_code(value, minimum, maximum):
    """Classify a finite, scaled reading with the portable alarm status codes."""
    if isfinite(value):
        if minimum is not None and value < minimum:
            return 1
        if maximum is not None and value > maximum:
            return 2
    return 0


def _measurement_columns(names, export_alarms):
    if not export_alarms:
        return names
    return tuple(field for name in names for field in (name, ALARM_STATUS_HEADER))


def _measurement_headers(names, export_alarms, channel_timestamps, time_columns):
    if channel_timestamps:
        yield CHANNEL_DATE_MARKER
        yield tuple(field for name in names
                    for field in ("Date", *_measurement_columns((name,), export_alarms)))
    else:
        yield (*time_columns, *_measurement_columns(names, export_alarms))


def _channel_date_sample(sample, codes):
    if sample.channel_offsets is None or len(sample.channel_offsets) != len(sample.values):
        raise ValueError(tr("Per-channel timestamps are missing from the readings."))
    row = []
    for index, (value, offset) in enumerate(zip(sample.values, sample.channel_offsets)):
        date = sample.timestamp + timedelta(seconds=offset)
        row.extend((date.strftime(ABSOLUTE_TIME_FORMAT), value))
        if codes is not None:
            row.append(codes[index])
    return row


def _xlsx_channel_date_sample(row, export_alarms):
    stride = 3 if export_alarms else 2
    result = []
    for index in range(0, len(row), stride):
        result.extend(_xlsx_sample(row[index], row[index + 1:index + stride]))
    return result


def _measurement_values(sample, codes):
    if codes is None:
        return sample.values
    return tuple(field for pair in zip(sample.values, codes) for field in pair)


def _csv_sample(sample, seconds_per_unit=1, codes=None):
    """Return one sample for the CSV writer, which uses a decimal point for floats."""
    elapsed = sample.minutes * (60 / seconds_per_unit)
    return sample.timestamp.strftime(ABSOLUTE_TIME_FORMAT)[:-3], elapsed, *_measurement_values(sample, codes)


def _xlsx_sample(absolute, numbers):
    """Keep finite readings numeric in Excel and represent non-finite readings as text."""
    values = (float(number) for number in numbers)
    return (absolute, *(value if isfinite(value) else str(value) for value in values))


def write_acquisition_copy(path, data, replace_existing):
    """Publish a complete snapshot of the configuration and available samples."""
    path = Path(path)
    xlsx = path.suffix.casefold() == ".xlsx"

    def rows():
        """Yield configuration rows followed by the optional measurement block."""
        yield from configuration_rows(data.instruments, export_alarms=data.export_alarms)
        if data.columns is not None:
            yield ()
            time_columns = XLSX_DATA_COLUMNS if xlsx else CSV_DATA_COLUMNS
            if data.export_alarms:
                limits = [channel.alarm_limits() for instrument in data.instruments
                          for channel in scanned_channels(instrument)]
            yield from _measurement_headers(data.columns, data.export_alarms, data.channel_timestamps, time_columns)
            for sample in data.samples:
                codes = None
                if data.export_alarms:
                    codes = sample.alarm_codes
                    if codes is None:
                        codes = [alarm_code(value, *limits_) for value, limits_ in zip(sample.values, limits)]
                if data.channel_timestamps:
                    row = _channel_date_sample(sample, codes)
                    yield _xlsx_channel_date_sample(row, data.export_alarms) if xlsx else row
                elif xlsx:
                    yield _xlsx_sample(sample.timestamp.strftime(ABSOLUTE_TIME_FORMAT)[:-3],
                                       (sample.minutes, *_measurement_values(sample, codes)))
                else:
                    yield _csv_sample(sample, codes=codes)

    if xlsx:
        _write_workbook(path, rows(), replace_existing)
        return
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            csv.writer(stream, delimiter=CSV_SEPARATOR).writerows(rows())
            stream.close()
            _publish_file(temporary, path, replace_existing)
        finally:
            temporary.unlink(missing_ok=True)


class RecordingError(OSError):
    """Report recording failures with the recovery journal location when available."""
    pass


class AcquisitionRecorder:
    """Stream each sweep to CSV and publish an XLSX workbook from a journal at the end."""
    def __init__(self, path, instruments, names, replace_existing, *, continuation=None, export_alarms=False,
                 channel_timestamps=False):
        """Store the target path and file headers before opening the stream."""
        self.path = path
        self.xlsx = path.suffix.casefold() == ".xlsx"
        self.replace_existing = replace_existing
        self.continuation = continuation
        self.prefix = [*configuration_rows(instruments, export_alarms=export_alarms), ()]
        self.channel_timestamps = channel_timestamps
        self.export_alarms = export_alarms
        self.prefix.extend(_measurement_headers(names, export_alarms, channel_timestamps, CSV_DATA_COLUMNS))
        self.stream = None
        self.journal = None
        self.needs_newline = False
        self.wrote_samples = False
        self.lock = QLockFile(str(path.resolve()) + ".lock")

    def __enter__(self):
        """Open the output or recovery journal and flush its configuration headers."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.lock.tryLock(0):
                raise OSError(tr("The acquisition file is already in use."))
            if self.continuation:
                if (self.channel_timestamps != self.continuation.channel_timestamps
                        or self.export_alarms != self.continuation.export_alarms):
                    raise OSError(tr("The recording options do not match the columns in the existing file."))
                self._verify_source()
            if self.xlsx:
                self.stream = NamedTemporaryFile(
                    mode="w", encoding="utf-8", newline="", dir=self.path.parent,
                    prefix=f"{self.path.stem}-", suffix=".partial.csv", delete=False,
                )
                self.journal = Path(self.stream.name)
            elif self.continuation:
                with self.path.open("rb") as source:
                    source.seek(-1, os.SEEK_END)
                    self.needs_newline = source.read(1) not in (b"\n", b"\r")
                raw = self.path.open("r+b")
                try:
                    self._verify_source(os.fstat(raw.fileno()))
                    raw.seek(0, os.SEEK_END)
                    self.stream = TextIOWrapper(raw, encoding="utf-8", newline="")
                except BaseException:
                    raw.close()
                    raise
            else:
                mode = "w" if self.replace_existing else "x"
                self.stream = self.path.open(mode, encoding="utf-8", newline="")
            delimiter = self.continuation.delimiter if self.continuation and not self.xlsx else CSV_SEPARATOR
            self.writer = csv.writer(self.stream, delimiter=delimiter)
            if self.xlsx or not self.continuation:
                self.writer.writerows(self.prefix)
            self.stream.flush()
        except OSError as exc:
            if self.stream is not None:
                self.stream.close()
            self.lock.unlock()
            raise self._error(exc) from exc
        return self

    def write(self, timestamp, relative_minutes, values, codes=None, *, channel_offsets=None):
        """Write and flush one sweep in the configured channel order."""
        try:
            if self.needs_newline:
                self.stream.write("\n")
                self.needs_newline = False
            time_unit = self.continuation.seconds_per_unit if self.continuation and not self.xlsx else 1
            sample = AcquisitionSample(timestamp, relative_minutes, values, channel_offsets=channel_offsets)
            row = (_channel_date_sample(sample, codes) if self.channel_timestamps
                   else _csv_sample(sample, time_unit, codes))
            self.writer.writerow(row)
            self.stream.flush()
            self.wrote_samples = True
        except OSError as exc:
            raise self._error(exc) from exc

    def __exit__(self, exc_type, exc, traceback):
        """Close the stream and finalize the workbook if the journal write succeeded."""
        try:
            self.stream.close()
            if self.xlsx and not isinstance(exc, RecordingError):
                self._finish_workbook()
        except Exception as error:
            raise self._error(error) from error
        finally:
            self.lock.unlock()

    def _verify_source(self, stat=None):
        if file_stamp(stat if stat is not None else self.path.stat()) != self.continuation.stamp:
            raise OSError(tr("The acquisition file changed since it was opened. Reload it before continuing."))

    def _error(self, error):
        """Describe the write failure and identify the recovery file if it exists."""
        message = tr("Could not save acquisition file {path}: {error}", path=self.path, error=error)
        if self.journal is not None:
            message += "\n" + tr("Recovery journal: {path}", path=self.journal)
        return RecordingError(message)

    def _finish_workbook(self):
        """Convert the recovery CSV to XLSX and remove the journal after publication."""
        if self.continuation:
            if self.wrote_samples:
                self._append_workbook()
            self.journal.unlink()
            return

        def rows():
            """Yield saved headers and convert each journal reading to an Excel cell value."""
            yield from self.prefix[:-1]
            yield self.prefix[-1] if self.channel_timestamps else (*XLSX_DATA_COLUMNS, *self.prefix[-1][2:])
            yield from self._workbook_journal_rows(60)

        _write_workbook(self.path, rows(), self.replace_existing)
        self.journal.unlink()

    def _append_workbook(self):
        """Publish the extended workbook atomically, retaining its original sheets."""
        from openpyxl import load_workbook

        self._verify_source()
        workbook = load_workbook(self.path)
        with NamedTemporaryFile(dir=self.path.parent, suffix=".xlsx", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            sheet = workbook["Datac"]
            for row in self._workbook_journal_rows(self.continuation.seconds_per_unit):
                sheet.append(row)
            workbook.save(temporary)
            self._verify_source()
            _publish_file(temporary, self.path, replace_existing=True)
        finally:
            workbook.close()
            temporary.unlink(missing_ok=True)

    def _workbook_journal_rows(self, seconds_per_unit):
        with self.journal.open(encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream, delimiter=CSV_SEPARATOR)
            for _ in self.prefix:
                next(reader)
            for row in reader:
                if self.channel_timestamps:
                    yield _xlsx_channel_date_sample(row, self.export_alarms)
                else:
                    absolute, seconds, *values = row
                    yield _xlsx_sample(absolute, (float(seconds) / seconds_per_unit, *values))


def _write_workbook(path, rows, replace_existing):
    """Write the rows to a temporary workbook and publish it according to the overwrite policy."""
    try:
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
    except ImportError as exc:
        raise ValueError(tr("XLSX recording requires openpyxl. Install it or select CSV in Settings.")) from exc
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Datac")
    with NamedTemporaryFile(dir=path.parent, suffix=".xlsx", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        for row in rows:
            cells = []
            for value in row:
                if isinstance(value, str):
                    cell = WriteOnlyCell(sheet, value=value)
                    cell.data_type = "s"
                    cells.append(cell)
                else:
                    cells.append(value)
            sheet.append(cells)
        workbook.save(temporary)
        _publish_file(temporary, path, replace_existing)
    finally:
        workbook.close()
        temporary.unlink(missing_ok=True)


def _publish_file(source, destination, replace_existing):
    """Publish a completed file while respecting the caller's overwrite choice."""
    if replace_existing:
        os.replace(source, destination)
        return
    try:
        os.link(source, destination)
        return
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EPERM, errno.ENOSYS, errno.ENOTSUP, errno.EXDEV):
            raise
    # Exclusive creation protects files created after the save dialog was accepted.
    with source.open("rb") as stream, destination.open("xb") as output:
        try:
            copyfileobj(stream, output)
            output.flush()
        except OSError:
            output.close()
            destination.unlink(missing_ok=True)
            raise

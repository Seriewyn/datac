"""Acquisition filename expansion and durable measurement recording."""

import csv
from dataclasses import dataclass, field, replace
from datetime import datetime
import errno
from io import StringIO, TextIOWrapper
from math import isfinite
import os
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QLockFile

from acquisition.configuration import (
    ALARM_STATUS_HEADER, ALARM_STATUS_MARKER, CSV_DATA_COLUMNS, DATA_SECONDS_PER_UNIT, XLSX_DATA_COLUMNS, InstrumentSettings,
    configuration_rows, read_configuration_stream,
)
from localization import tr
from instruments.drivers import IDN


LEGACY_DEFAULT_TEMPLATE = "acquisition_%A%M%d-%h-%m-%s"
DEFAULT_TEMPLATE = "%A%M%d-%h-%m-%s_data"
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


@dataclass(frozen=True)
class RecordingContinuation:
    """Carry the on-disk format and the last recorded time into the scan worker."""
    stamp: tuple[int, ...]
    seconds_per_unit: int
    timestamp: datetime
    minutes: float
    export_alarms: bool = False

    @classmethod
    def from_acquisition(cls, recorded):
        if (recorded is None or recorded.source_stamp is None or not recorded.samples
                or recorded.source_rows != len(recorded.samples) or recorded.source is None
                or not recorded.source.is_file()):
            return None
        last = recorded.samples[-1]
        return cls(recorded.source_stamp, recorded.source_seconds_per_unit,
                   last.timestamp, last.minutes, recorded.export_alarms)


def acquisition_template(settings):
    """Return the configured filename template, migrating the previous built-in default."""
    template = settings.value("acquisition/filename_template", DEFAULT_TEMPLATE, type=str)
    return DEFAULT_TEMPLATE if template == LEGACY_DEFAULT_TEMPLATE else template


def acquisition_filename(template, file_format, timestamp):
    """Expand DATAC date codes and add the extension selected for this acquisition."""
    template = template.strip()
    if not template or "/" in template or "\\" in template:
        raise ValueError(tr("Enter a filename without a directory."))

    def expand(match):
        """Expand one percent escape or report an unknown date code."""
        code = match.group(1)
        if code == "%":
            return "%"
        if code not in DATE_CODES:
            raise ValueError(tr("Unknown naming code: {code}", code=match.group()))
        return timestamp.strftime(DATE_CODES[code])

    name = re.sub(r"%(.|$)", expand, template)
    if os.name == "nt":
        name = name.replace(":", "-")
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
    """Choose the user name, the generated alias or the model and VISA resource."""
    return instrument.name or instrument.default_name or f"{instrument.model} · {instrument.port}"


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
                           export_alarms=recorded.export_alarms)


def _read_acquisition_rows(rows, *, xlsx=False):
    """Parse configuration rows and read the measurement block if it is present."""
    prefix = StringIO(newline="")
    writer = csv.writer(prefix)
    columns = None
    export_alarms = False
    configuration_width = 0
    for row in rows:
        if tuple(row) == ALARM_STATUS_MARKER:
            export_alarms = True
            continue
        header = tuple(row[:2])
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
    data = AcquisitionData(instruments, has_channels, columns, export_alarms=export_alarms)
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
            if len(row) != len(columns) * (2 if export_alarms else 1) + 2:
                raise ValueError()
            timestamp = row[0] if isinstance(row[0], datetime) else datetime.strptime(row[0], ABSOLUTE_TIME_FORMAT)
            elapsed = float(str(row[1]).replace(",", "."))
            if not isfinite(elapsed) or elapsed < 0:
                raise ValueError()
            minutes = elapsed * (seconds_per_unit / 60)
            readings = row[2::2] if export_alarms else row[2:]
            values = [float(str(value).replace(",", ".")) if value not in (None, "") else float("nan")
                      for value in readings]
            codes = None
            if export_alarms:
                raw_codes = row[3::2]
                if any(str(code) not in ("0", "1", "2") for code in raw_codes):
                    raise ValueError
                codes = [int(code) for code in raw_codes]
            data.samples.append(AcquisitionSample(timestamp, minutes, values, codes))
        except (ValueError, TypeError) as exc:
            raise ValueError(tr("Invalid acquisition data row {row}.", row=number)) from exc
    return data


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
            data = _read_acquisition_rows(csv.reader(stream, strict=True))
    data.source = path.absolute()
    data.source_rows = len(data.samples)
    if file_stamp(path.stat()) != stamp:
        raise OSError(tr("The acquisition file changed while it was being read."))
    data.source_stamp = stamp
    return data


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
        yield from configuration_rows(data.instruments)
        if data.columns is not None:
            yield ()
            time_columns = XLSX_DATA_COLUMNS if xlsx else CSV_DATA_COLUMNS
            if data.export_alarms:
                yield ALARM_STATUS_MARKER
                limits = [channel.alarm_limits() for instrument in data.instruments
                          for channel in scanned_channels(instrument)]
            yield (*time_columns, *_measurement_columns(data.columns, data.export_alarms))
            for sample in data.samples:
                codes = None
                if data.export_alarms:
                    codes = sample.alarm_codes
                    if codes is None:
                        codes = [alarm_code(value, *limits_) for value, limits_ in zip(sample.values, limits)]
                if xlsx:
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
            csv.writer(stream).writerows(rows())
            stream.close()
            _publish_file(temporary, path, replace_existing)
        finally:
            temporary.unlink(missing_ok=True)


class RecordingError(OSError):
    """Report recording failures with the recovery journal location when available."""
    pass


class AcquisitionRecorder:
    """Stream each sweep to CSV and publish an XLSX workbook from a journal at the end."""
    def __init__(self, path, instruments, names, replace_existing, *, continuation=None, export_alarms=False):
        """Store the target path and file headers before opening the stream."""
        self.path = path
        self.xlsx = path.suffix.casefold() == ".xlsx"
        self.replace_existing = replace_existing
        self.continuation = continuation
        self.prefix = [*configuration_rows(instruments), ()]
        if export_alarms:
            self.prefix.append(ALARM_STATUS_MARKER)
        self.prefix.append((*CSV_DATA_COLUMNS, *_measurement_columns(names, export_alarms)))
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
            self.writer = csv.writer(self.stream)
            if self.xlsx or not self.continuation:
                self.writer.writerows(self.prefix)
            self.stream.flush()
        except OSError as exc:
            if self.stream is not None:
                self.stream.close()
            self.lock.unlock()
            raise self._error(exc) from exc
        return self

    def write(self, timestamp, relative_minutes, values, codes=None):
        """Write and flush one sweep in the configured channel order."""
        try:
            if self.needs_newline:
                self.stream.write("\n")
                self.needs_newline = False
            time_unit = self.continuation.seconds_per_unit if self.continuation and not self.xlsx else 1
            self.writer.writerow(_csv_sample(AcquisitionSample(timestamp, relative_minutes, values),
                                            time_unit, codes))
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
            yield (*XLSX_DATA_COLUMNS, *self.prefix[-1][2:])
            with self.journal.open(encoding="utf-8", newline="") as stream:
                reader = csv.reader(stream)
                for _ in self.prefix:
                    next(reader)
                for absolute, seconds, *values in reader:
                    yield _xlsx_sample(absolute, (float(seconds) / 60, *values))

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
            with self.journal.open(encoding="utf-8", newline="") as stream:
                reader = csv.reader(stream)
                for _ in self.prefix:
                    next(reader)
                for absolute, seconds, *values in reader:
                    elapsed = float(seconds) / self.continuation.seconds_per_unit
                    sheet.append(_xlsx_sample(absolute, (elapsed, *values)))
            workbook.save(temporary)
            self._verify_source()
            _publish_file(temporary, self.path, replace_existing=True)
        finally:
            workbook.close()
            temporary.unlink(missing_ok=True)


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

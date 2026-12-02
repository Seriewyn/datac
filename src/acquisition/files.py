"""Acquisition filename expansion and durable measurement recording."""

import csv
from dataclasses import dataclass, field, replace
from datetime import datetime
import errno
from io import StringIO
from math import isfinite
import os
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import NamedTemporaryFile

from acquisition.configuration import DATA_COLUMNS, DATA_HEADERS, InstrumentSettings, configuration_rows, read_configuration_stream
from localization import tr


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


@dataclass
class AcquisitionData:
    """Saved instrument configuration and optional measurement data with source-file metadata."""
    instruments: list[InstrumentSettings]
    has_channels: bool = True
    columns: tuple[str, ...] | None = None
    samples: list[AcquisitionSample] = field(default_factory=list)
    source: Path | None = None
    source_rows: int = 0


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
            replace(device, channels=channels, name=instrument_display_name(device), default_name="")
            for device in devices if (channels := scanned_channels(device))
        ]

    # Readings are stored in the recorded order, which can differ from the UI selection order.
    remaining = {device.port: device for device in instruments}
    ordered = [remaining.pop(device.port) for device in recorded.instruments if device.port in remaining]
    ordered.extend(remaining.values())
    if scanned_configuration(ordered) != scanned_configuration(recorded.instruments):
        return AcquisitionData(instruments)
    return AcquisitionData(ordered, columns=recorded.columns, samples=recorded.samples)


def _read_acquisition_rows(rows):
    """Parse configuration rows and read the measurement block if it is present."""
    prefix = StringIO(newline="")
    writer = csv.writer(prefix)
    columns = None
    for row in rows:
        if tuple(row[:2]) in DATA_HEADERS:
            columns = tuple(row[2:])
            break
        writer.writerow(row)
    prefix.seek(0)
    instruments, has_channels = read_configuration_stream(prefix)
    data = AcquisitionData(instruments, has_channels, columns)
    if columns is None:
        return data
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
            if len(row) != len(columns) + 2:
                raise ValueError()
            timestamp = row[0] if isinstance(row[0], datetime) else datetime.strptime(row[0], ABSOLUTE_TIME_FORMAT)
            minutes = float(str(row[1]).replace(",", "."))
            if not isfinite(minutes) or minutes < 0:
                raise ValueError()
            values = [float(str(value).replace(",", ".")) if value not in (None, "") else float("nan")
                      for value in row[2:]]
            data.samples.append(AcquisitionSample(timestamp, minutes, values))
        except (ValueError, TypeError) as exc:
            raise ValueError(tr("Invalid acquisition data row {row}.", row=number)) from exc
    return data


def read_acquisition(path):
    """Load a DATAC CSV or XLSX file and attach the source path and sample count."""
    path = Path(path)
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
                data = _read_acquisition_rows(iter(sheet.values))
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
    return data


def _csv_sample(sample, decimal):
    """Format one sample as a timestamp and decimal strings for CSV output."""
    numbers = (str(value).replace(".", decimal) for value in (sample.minutes, *sample.values))
    return sample.timestamp.strftime(ABSOLUTE_TIME_FORMAT)[:-3], *numbers


def _xlsx_sample(absolute, numbers):
    """Keep finite readings numeric in Excel and represent non-finite readings as text."""
    values = (float(number) for number in numbers)
    return (absolute, *(value if isfinite(value) else str(value) for value in values))


def write_acquisition_copy(path, data, decimal, replace_existing):
    """Publish a complete snapshot of the configuration and available samples."""
    path = Path(path)

    def rows():
        """Yield configuration rows followed by the optional measurement block."""
        yield from configuration_rows(data.instruments)
        if data.columns is not None:
            yield ()
            yield (*DATA_COLUMNS, *data.columns)
            for sample in data.samples:
                if path.suffix.casefold() == ".xlsx":
                    yield _xlsx_sample(sample.timestamp.strftime(ABSOLUTE_TIME_FORMAT)[:-3],
                                       (sample.minutes, *sample.values))
                else:
                    yield _csv_sample(sample, decimal)

    if path.suffix.casefold() == ".xlsx":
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
    def __init__(self, path, instruments, names, decimal_separator, replace_existing):
        """Store the target path, numeric format and file headers before opening the stream."""
        self.path = path
        self.xlsx = path.suffix.casefold() == ".xlsx"
        self.replace_existing = replace_existing
        self.decimal_separator = "." if self.xlsx else decimal_separator
        self.prefix = [*configuration_rows(instruments), (), (*DATA_COLUMNS, *names)]
        self.stream = None
        self.journal = None

    def __enter__(self):
        """Open the output or recovery journal and flush its configuration headers."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.xlsx:
                self.stream = NamedTemporaryFile(
                    mode="w", encoding="utf-8", newline="", dir=self.path.parent,
                    prefix=f"{self.path.stem}-", suffix=".partial.csv", delete=False,
                )
                self.journal = Path(self.stream.name)
            else:
                mode = "w" if self.replace_existing else "x"
                self.stream = self.path.open(mode, encoding="utf-8", newline="")
            self.writer = csv.writer(self.stream)
            self.writer.writerows(self.prefix)
            self.stream.flush()
        except OSError as exc:
            if self.stream is not None:
                self.stream.close()
            raise self._error(exc) from exc
        return self

    def write(self, timestamp, relative_minutes, values):
        """Write and flush one sweep in the configured channel order."""
        try:
            self.writer.writerow(_csv_sample(AcquisitionSample(timestamp, relative_minutes, values),
                                            self.decimal_separator))
            self.stream.flush()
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

    def _error(self, error):
        """Describe the write failure and identify the recovery file if it exists."""
        message = tr("Could not save acquisition file {path}: {error}", path=self.path, error=error)
        if self.journal is not None:
            message += "\n" + tr("Recovery journal: {path}", path=self.journal)
        return RecordingError(message)

    def _finish_workbook(self):
        """Convert the recovery CSV to XLSX and remove the journal after publication."""
        def rows():
            """Yield saved headers and convert each journal reading to an Excel cell value."""
            yield from self.prefix
            with self.journal.open(encoding="utf-8", newline="") as stream:
                reader = csv.reader(stream)
                for _ in self.prefix:
                    next(reader)
                for absolute, *numbers in reader:
                    yield _xlsx_sample(absolute, numbers)

        _write_workbook(self.path, rows(), self.replace_existing)
        self.journal.unlink()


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

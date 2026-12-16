"""Reproduce a DATAC acquisition plot using pandas and Matplotlib."""

# Requires pandas, matplotlib and openpyxl for XLSX.
# Graphical open and save dialogs use PySide6. Explicit paths work without it.

import argparse
from collections import Counter
import csv
from itertools import cycle
from math import floor, log10
from pathlib import Path
import re

import matplotlib
from matplotlib.mathtext import MathTextParser
from matplotlib.ticker import ScalarFormatter
import numpy as np
import pandas as pd


# DATAC_ACQUISITION_SETTINGS


def read_acquisition(path, row_limit=None):
    """Read the channel headers and samples from a DATAC acquisition."""
    export_alarms = False
    channel_dates = False
    if path.suffix.casefold() == ".xlsx":
        sheet = pd.read_excel(path, sheet_name="Datac", header=None, dtype=object, keep_default_na=False)
        headers = (tuple(row) for row in sheet.iloc[:, :2].itertuples(index=False, name=None))
        for index, header in enumerate(headers):
            if header[:1] == ALARM_STATUS_MARKER:
                export_alarms = str(header[1]) == "1"
            if header == (*CHANNEL_DATE_MARKER, ""):
                channel_dates = True
                continue
            if channel_dates or header in DATA_SECONDS_PER_UNIT:
                headings = sheet.iloc[index].tolist()
                while headings and headings[-1] == "":
                    headings.pop()
                end = None if row_limit is None else index + 1 + row_limit
                data = sheet.iloc[index + 1:end, :len(headings)]
                return measurement_data(headings, data, export_alarms, DATA_SECONDS_PER_UNIT.get(header),
                                        channel_dates=channel_dates)
    else:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            stream.readline()
            delimiter = ";" if stream.readline().startswith("Device;Port;") else ","
            stream.seek(0)
            for row in csv.reader(stream, delimiter=delimiter):
                if tuple(row[:1]) == ALARM_STATUS_MARKER:
                    export_alarms = str(row[1]) == "1"
                if tuple(row) == CHANNEL_DATE_MARKER:
                    channel_dates = True
                    continue
                header = tuple(row[:2])
                if channel_dates or header in DATA_SECONDS_PER_UNIT:
                    data = pd.read_csv(stream, sep=delimiter, header=None, names=range(len(row)),
                                       dtype=str, keep_default_na=False, nrows=row_limit)
                    return measurement_data(row, data, export_alarms, DATA_SECONDS_PER_UNIT.get(header),
                                            channel_dates=channel_dates)
    raise ValueError(f"No DATAC measurements found in {path}")


def measurement_data(headings, data, export_alarms, seconds_per_unit, *, channel_dates=False):
    if channel_dates:
        stride = 3 if export_alarms else 2
        dates = data.iloc[:, ::stride]
        readings = data.iloc[:, [0, 0, *range(1, len(headings), stride)]].copy()
        readings.attrs["channel_dates"] = dates
        return headings[1::stride], readings, 1
    labels = headings[2:]
    if export_alarms:
        return labels[::2], data.iloc[:, [0, 1, *range(2, len(labels) + 2, 2)]], seconds_per_unit
    return labels, data, seconds_per_unit


def numeric(column):
    """Convert an acquisition column to numbers, accepting decimal commas and points."""
    return pd.to_numeric(column.astype(str).str.replace(",", ".", regex=False), errors="coerce")


def plot_time(data, seconds_per_unit, origin=None, *, channel=0):
    dates = data.attrs.get("channel_dates")
    if dates is None and origin is None:
        return numeric(data.iloc[:, 1]) * seconds_per_unit / SECONDS_PER_UNIT
    timestamps = data.iloc[:, 0] if dates is None else dates.iloc[:, channel]
    timestamps = pd.to_datetime(timestamps, format="%d/%m/%Y %H:%M:%S.%f")
    if origin is None:
        origin = pd.to_datetime(dates.iloc[0, 0], format="%d/%m/%Y %H:%M:%S.%f")
    return (timestamps - pd.Timestamp(origin)).dt.total_seconds() / SECONDS_PER_UNIT


def plot_coordinates(time, values):
    """Reproduce the axis transformation active in DATAC at export time."""
    x = time.to_numpy(dtype=float)
    y = values.to_numpy(dtype=float)
    if COORDINATE_MODE in ("derivative", "phase"):
        with np.errstate(divide="ignore", invalid="ignore"):
            slope = np.diff(y) / np.diff(x)
        return (y if COORDINATE_MODE == "phase" else x)[:-1], slope
    if SUBTRACT_MEAN:
        y = y - np.mean(y)
    if COORDINATE_MODE == "fft":
        if len(x) == 1 or x[-1] == x[0]:
            return np.array([0.0]), np.array([abs(np.mean(y))])
        spacing = np.diff(x)
        if np.any(np.abs(spacing - spacing[0]) > abs(spacing[0]) / 1000):
            uniform = np.linspace(x[0], x[-1], len(x))
            y = np.interp(uniform, x, y)
        interval = (x[-1] - x[0]) / (len(x) - 1)
        frequencies = np.fft.rfftfreq(len(y), interval)
        amplitude = np.abs(np.fft.rfft(y) / len(y))
        if LOG_AXES[0]:
            return frequencies[1:], amplitude[1:]
        return frequencies, amplitude
    return x, y


def input_path(filename):
    """Validate and expand a CSV or XLSX path provided through the command line."""
    path = Path(filename).expanduser()
    if path.suffix.casefold() not in (".csv", ".xlsx"):
        raise argparse.ArgumentTypeError("expected a DATAC .csv or .xlsx file")
    return path


def channel_label(label):
    """Prepare a channel name for Matplotlib and retain invalid formulas as literal text."""
    normalized = re.sub(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$", r"$\1$", label)
    if "$" in normalized:
        try:
            MathTextParser("path").parse(normalized)
        except ValueError:
            return re.sub(r"(?<!\\)\$", lambda _: r"\$", label)
    return normalized


def alternate_curves(labels, data, palette):
    """Match unambiguous channel styles and rescale the readings in the supplied acquisition."""
    original_channels = [label for _, _, channels in DATA_FILES for label in channels]
    original_counts = Counter(original_channels)
    input_counts = Counter(labels)
    styles = {
        original_channels[curve["column"] - 2]: curve for curve in CURVES
        if original_counts[original_channels[curve["column"] - 2]] == 1
        and input_counts[original_channels[curve["column"] - 2]] == 1
    }
    used_colors = {curve["color"] for curve in styles.values()}
    colors = cycle([color for color in palette if color not in used_colors] or palette)
    for column, header in enumerate(labels, start=2):
        values = numeric(data.iloc[:, column])
        finite_values = values[values.abs() < float("inf")]
        peak = finite_values.abs().max() if not finite_values.empty else 0
        exponent = floor(log10(peak)) if SCALE_ENABLED and peak else 0
        label = header or f"Channel {column - 1}"
        if SCALE_ENABLED:
            factor = "×1" if exponent == 0 else "×10"
            if exponent not in (0, 1):
                factor += str(exponent).translate(str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"))
            label = f"{label} ({factor})"
        style = styles.get(header)
        if style is None:
            style = dict(color=next(colors), linestyle="-", marker="o", width=1.5, marker_size=5.25)
        style = {**style, "label": channel_label(label), "exponent": exponent}
        if REFERENCE_MODE and not style.get("reference_scale") and not finite_values.empty:
            low, high = float(finite_values.min()), float(finite_values.max())
            reference = low / 2 + high / 2
            spread = max(abs(high - reference), abs(reference - low))
            style["reference_scale"] = reference, (spread / 4.5 or abs(reference) / 10 or 1.0)
        yield values, style


class DecimalFormatter(ScalarFormatter):
    """Apply the graph decimal separator to Matplotlib axis values."""
    def __call__(self, value, position=None):
        """Format a tick value with the chosen decimal separator."""
        return super().__call__(value, position).replace(".", DECIMAL_SEPARATOR)

    def format_data_short(self, value):
        """Use the same decimal separator when Matplotlib displays a coordinate."""
        return super().format_data_short(value).replace(".", DECIMAL_SEPARATOR)


IMAGE_FILTERS = {
    "PNG image (*.png)": ".png",
    "JPEG image (*.jpg)": ".jpg",
    "PDF document (*.pdf)": ".pdf",
    "SVG image (*.svg)": ".svg",
}


def image_path(filename):
    """Validate that the destination has an extension supported by the image export."""
    path = Path(filename).expanduser()
    if path.suffix.casefold() not in IMAGE_FILTERS.values():
        raise argparse.ArgumentTypeError("expected a path ending in .png, .jpg, .pdf or .svg")
    return path


def choose_input_path():
    """Open a file dialog for a DATAC CSV or XLSX acquisition."""
    try:
        from PySide6.QtWidgets import QApplication, QFileDialog
    except ImportError as exc:
        raise RuntimeError("The open dialog requires PySide6. Use --input FILE to specify a path.") from exc

    app = QApplication.instance() or QApplication(["DATAC graph"])
    directory = DATA_FILE.parent if DATA_FILE.parent.is_dir() else Path.cwd()
    filename, _ = QFileDialog.getOpenFileName(
        None, "Open acquisition", str(directory), "DATAC acquisitions (*.csv *.xlsx)",
    )
    return input_path(filename) if filename else None


def choose_image_path(data_file):
    """Open a save dialog with a name derived from the current input file."""
    try:
        from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    except ImportError as exc:
        raise RuntimeError("The save dialog requires PySide6. Use --save FILE to save directly.") from exc

    app = QApplication.instance() or QApplication(["DATAC graph"])
    stem = data_file.stem.removesuffix("_data") or data_file.stem
    suggested = Path.cwd() / f"{stem}_img.png"
    filename, selected = QFileDialog.getSaveFileName(
        None, "Save figure", str(suggested), ";;".join(IMAGE_FILTERS),
    )
    if not filename:
        return None
    path = Path(filename)
    suffix = IMAGE_FILTERS.get(selected, ".png")
    if path.name == suggested.name:
        path = path.with_suffix(suffix)
    elif not path.suffix:
        path = path.with_suffix(suffix)
    if path != Path(filename) and (path.exists() or path.is_symlink()):
        choice = QMessageBox.question(
            None, "Replace existing file?", f"The file already exists:\n{path}\n\nReplace it?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return None
    return image_path(path)


def main():
    """Parse CLI options, rebuild the figure and either display or save it."""
    parser = argparse.ArgumentParser(description="Reproduce a DATAC graph.")
    parser.add_argument("-i", "--input", nargs="?", const=True, type=input_path, metavar="FILE",
                        help="Plot another DATAC CSV or XLSX acquisition. Omit FILE to choose it in a dialog.")
    parser.add_argument("-s", "--save", nargs="?", const=True, type=image_path, metavar="FILE",
                        help="Save the graph instead of displaying it. Omit FILE to choose it in a dialog.")
    args = parser.parse_args()
    base = Path(__file__).resolve().parent
    data_file = args.input if args.input is not None else base / DATA_FILES[0][0]
    output = args.save
    try:
        if data_file is True:
            data_file = choose_input_path()
            if data_file is None:
                return
        if output is True:
            output = choose_image_path(data_file)
            if output is None:
                return
    except (RuntimeError, argparse.ArgumentTypeError) as exc:
        parser.error(str(exc))
    if output is not None:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    window_left = None
    try:
        if args.input is None:
            columns = {}
            offset = 2
            for filename, row_count, expected in DATA_FILES:
                labels, data, seconds_per_unit = read_acquisition(base / filename, row_count)
                if tuple(labels) != expected:
                    raise ValueError(f"The original channel headers have changed in {filename}.")
                for column in range(len(labels)):
                    time = plot_time(data, seconds_per_unit, TIMELINE_START, channel=column)
                    columns[offset + column] = time, numeric(data.iloc[:, column + 2])
                offset += len(labels)
            curves = ((curve, *columns[curve["column"]]) for curve in CURVES)
        else:
            labels, data, seconds_per_unit = read_acquisition(data_file)
            if not labels or data.empty:
                raise ValueError(f"No channel samples found in {data_file}")
            times = [plot_time(data, seconds_per_unit, channel=column) for column in range(len(labels))]
            if WINDOW_SECONDS is not None:
                window_left = max(time.max() for time in times) - WINDOW_SECONDS / SECONDS_PER_UNIT
            palette = plt.rcParams["axes.prop_cycle"].by_key()["color"]
            curves = ((curve, time, values) for time, (values, curve) in zip(times, alternate_curves(labels, data, palette)))
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))
    figure, axes = plt.subplots(figsize=FIGURE_SIZE, layout="constrained")
    if PLOT_ASPECT_RATIO is not None:
        axes.set_box_aspect(1 / PLOT_ASPECT_RATIO)
    figure.patch.set_facecolor(BACKGROUND)
    axes.set_facecolor(BACKGROUND)
    for curve, time, values in curves:
        exponent = curve["exponent"]
        if exponent < -323:
            values = values * 1e308 * 1e16
        elif exponent:
            values = values / 10.0 ** exponent
        if reference_scale := curve.get("reference_scale"):
            reference, scale = reference_scale
            values = (values - reference) / scale
        x, y = plot_coordinates(time, values)
        axes.plot(x, y, label=curve["label"], color=curve["color"],
                  linestyle=curve["linestyle"], marker=curve["marker"],
                  linewidth=curve["width"], markersize=curve["marker_size"], antialiased=False)
    axes.set(xlabel=X_LABEL, ylabel=Y_LABEL)
    if LOG_AXES[0]:
        axes.set_xscale("log", nonpositive="mask")
    if LOG_AXES[1]:
        axes.set_yscale("log", nonpositive="mask")
    if args.input is None or not AUTO_RANGE[0]:
        axes.set_xlim(X_LIMITS)
    elif COORDINATE_MODE != "phase" and not LOG_AXES[0]:
        axes.set_xlim(left=max(0, window_left) if window_left is not None else 0)
    elif window_left is not None and window_left > 0:
        axes.set_xlim(left=window_left)
    if REFERENCE_MODE:
        axes.set_ylim(-5, 5)
        axes.set_yticks(range(-5, 6))
        axes.tick_params(axis="y", labelleft=False)
        axes.axhline(0, color=FOREGROUND, linewidth=1.2, zorder=1.5)
    elif args.input is None or not AUTO_RANGE[1]:
        axes.set_ylim(Y_LIMITS)
    axes.tick_params(colors=FOREGROUND, labelsize=13)
    axes.xaxis.label.set_fontsize(15)
    axes.yaxis.label.set_fontsize(15)
    for axis, logarithmic in zip((axes.xaxis, axes.yaxis), LOG_AXES):
        if not logarithmic:
            formatter = DecimalFormatter(useOffset=False, useLocale=False)
            formatter.set_scientific(False)
            axis.set_major_formatter(formatter)
    axes.xaxis.label.set_color(FOREGROUND)
    axes.yaxis.label.set_color(FOREGROUND)
    for spine in axes.spines.values():
        spine.set_color(FOREGROUND)
    for axis, enabled in zip(("x", "y"), GRID_AXES):
        if enabled:
            opacity = max(64 / 255, GRID_OPACITY) if REFERENCE_MODE and axis == "y" else GRID_OPACITY
            axes.grid(True, axis=axis, color=FOREGROUND, alpha=opacity)
        else:
            axes.grid(False, axis=axis)
    if axes.get_legend_handles_labels()[0]:
        axes.legend(loc="upper left", bbox_to_anchor=(0, -0.16), frameon=False,
                    labelcolor=FOREGROUND, ncol=LEGEND_COLUMNS, fontsize=13)
    if output is None:
        plt.show()
    else:
        file_format = output.suffix[1:].casefold()
        if file_format in ("png", "jpg"):
            figure.savefig(output, format=file_format, dpi=200)
        else:
            figure.savefig(output, format=file_format)


if __name__ == "__main__":
    main()

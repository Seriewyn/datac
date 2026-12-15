from pathlib import Path

from PySide6.QtCore import QLocale, QSettings, QStandardPaths

from localization import current_language


ALARMS_ENABLED_KEY = "acquisition/alarms_enabled"
EXPORT_ALARMS_KEY = "alarms/export_status"
ALARM_EMAIL_DELAY_KEY = "alarms/email_delay_minutes"
FONT_SIZE_KEY = "interface/font_size"
MIN_FONT_SIZE = 12
MAX_FONT_SIZE = 22
DEFAULT_FONT_SIZE = 15
GRAPH_SCALE_MODE_KEY = "graph/scale_mode"
GRAPH_SCALE_MODES = (("Normalized", "normalized"), ("Raw values", "raw"), ("Reference", "reference"))


def graph_scale_mode(settings: QSettings) -> str:
    default = "normalized" if settings.value("graph/scale", True, type=bool) else "raw"
    mode = settings.value(GRAPH_SCALE_MODE_KEY, default, type=str)
    return mode if mode in dict(GRAPH_SCALE_MODES).values() else default


def interface_font_size(settings: QSettings) -> int:
    """Read the saved interface size in logical pixels."""
    try:
        size = settings.value(FONT_SIZE_KEY, DEFAULT_FONT_SIZE, type=int)
    except (TypeError, ValueError):
        size = DEFAULT_FONT_SIZE
    return max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, size))


def interface_decimal_separator() -> str:
    """Choose the decimal separator for fields displayed in the interface."""
    return "," if current_language() == "fr" else "."


def decimal_locale(separator: str) -> QLocale:
    """Create a numeric Qt locale with the chosen decimal separator and no grouping."""
    locale = QLocale(QLocale.Language.French) if separator == "," else QLocale.c()
    locale.setNumberOptions(QLocale.NumberOption.OmitGroupSeparator | QLocale.NumberOption.RejectGroupSeparator)
    return locale


def display_decimal(text: str, separator: str) -> str:
    """Format a canonical decimal string with the requested separator."""
    return text.replace(".", separator)


def dialog_directory(settings: QSettings, key: str, *fallback_keys: str) -> Path:
    """Resolve the first available saved folder, falling back to Documents."""
    for candidate in (key, *fallback_keys):
        directory = settings.value(candidate, "", type=str)
        if directory and Path(directory).is_dir():
            return Path(directory)
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))


def remember_dialog_directory(settings: QSettings, key: str, filename: str | Path) -> None:
    """Persist the parent directory of the file chosen by the user."""
    settings.setValue(key, str(Path(filename).absolute().parent))

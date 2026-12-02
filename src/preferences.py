from pathlib import Path

from PySide6.QtCore import QLocale, QSettings, QStandardPaths

from localization import current_language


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

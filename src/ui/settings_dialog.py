from datetime import datetime
import os
from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QSlider, QToolButton, QWidget,
)

from acquisition.files import acquisition_filename, acquisition_template
from ui.appearance import action_icon, apply_theme
from ui.file_dialog import choose_file
from ui.file_icons import file_dialog_icon
from localization import tr
from ui.messages import MessageBox
from preferences import FONT_SIZE_KEY, MAX_FONT_SIZE, MIN_FONT_SIZE, dialog_directory, interface_font_size


class SettingsDialog(QDialog):
    """Edit interface and acquisition preferences in one dialog."""
    def __init__(self, settings, parent=None):
        """Load saved values, build the settings form and show a filename preview."""
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle(tr("Settings"))
        self.setMinimumWidth(660)
        form = QFormLayout(self)
        form.setContentsMargins(20, 18, 20, 18)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)

        self.language = self._combo([("English", "en"), ("Français", "fr")],
                                    "interface/language", "en")
        form.addRow(tr("Language"), self.language)
        self.theme = self._combo([(tr("Auto"), "auto"), (tr("Light"), "light"), (tr("Dark"), "dark")],
                                 "interface/theme", "auto")
        form.addRow(tr("Appearance"), self.theme)

        font_row = QHBoxLayout()
        self.font_size = QSlider(Qt.Orientation.Horizontal)
        self.font_size.setRange(MIN_FONT_SIZE, MAX_FONT_SIZE)
        self.font_size.setValue(interface_font_size(settings))
        font_value = QLabel(f"{self.font_size.value()} px")
        self.font_size.valueChanged.connect(lambda size: font_value.setText(f"{size} px"))
        font_label = QLabel(tr("Font size"))
        font_label.setBuddy(self.font_size)
        font_row.addWidget(self.font_size, stretch=1)
        font_row.addWidget(font_value)
        form.addRow(font_label, font_row)
        self._add_separator(form)

        folder_row = QWidget()
        folder_layout = QHBoxLayout(folder_row)
        folder_layout.setContentsMargins(0, 0, 0, 0)
        self.folder = QLineEdit(settings.value(
            "acquisition/directory", str(dialog_directory(settings, "acquisition/directory")), type=str,
        ))
        browse = self.browse_button = QToolButton()
        browse.setIcon(file_dialog_icon(self.palette(), "folder"))
        browse.setToolTip(tr("Choose folder…"))
        browse.setAccessibleName(tr("Choose folder…"))
        browse.clicked.connect(self._choose_folder)
        folder_layout.addWidget(self.folder, stretch=1)
        folder_layout.addWidget(browse)
        form.addRow(tr("Output folder"), folder_row)

        self.template = QLineEdit(acquisition_template(settings))
        form.addRow(tr("Filename template"), self.template)
        aid = QLabel(tr(
            "Naming codes: %d day, %M month, %A four-digit year, %a two-digit year, %h hour, "
            "%m minute, %s second, %% percent sign."
        ))
        aid.setWordWrap(True)
        aid.setStyleSheet("color: palette(placeholder-text);")
        form.addRow("", aid)
        if os.name == "nt":
            windows_note = QLabel(tr("On Windows, colons in filenames become hyphens."))
            windows_note.setWordWrap(True)
            windows_note.setStyleSheet("color: palette(placeholder-text);")
            form.addRow("", windows_note)

        self.file_format = self._combo([("CSV (.csv)", "csv"), ("Excel (.xlsx)", "xlsx")],
                                       "acquisition/format", "csv")
        form.addRow(tr("File format"), self.file_format)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview.setStyleSheet("QLabel { background: palette(alternate-base); padding: 8px; border-radius: 4px; }")
        form.addRow(tr("Preview"), self.preview)
        self._add_separator(form)

        self.decimal = self._combo([(".", "."), (",", ",")], "acquisition/decimal_separator", ".")
        form.addRow(tr("Decimal separator"), self.decimal)
        self.clipboard = QLineEdit(settings.value("clipboard/csv_separator", ",", type=str))
        form.addRow(tr("Clipboard CSV separator (one character)"), self.clipboard)

        self.apply_button = QPushButton(tr("Apply"))
        self.apply_button.setDefault(True)
        self.apply_button.setIcon(action_icon(self.palette(), "check"))
        self.apply_button.clicked.connect(self._save)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(self.apply_button)
        form.addRow(actions)
        self.template.textChanged.connect(self._update_preview)
        self.file_format.currentIndexChanged.connect(self._update_preview)
        self.file_format.currentIndexChanged.connect(self._warn_xlsx_recording)
        self._update_preview()

    def _warn_xlsx_recording(self):
        """Explain the temporary CSV journal when XLSX recording is selected."""
        if self.file_format.currentData() == "xlsx":
            MessageBox.warning(
                self, tr("XLSX recording"),
                tr("To keep recording efficient, DATAC writes each measurement to a temporary CSV file. "
                   "It generates the XLSX workbook when the acquisition ends."),
            )

    def changeEvent(self, event):
        """Refresh the button icons after a theme change."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "apply_button"):
            self.apply_button.setIcon(action_icon(self.palette(), "check"))
            self.browse_button.setIcon(file_dialog_icon(self.palette(), "folder"))

    @staticmethod
    def _add_separator(form):
        """Insert a horizontal separator between sections of the form."""
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        form.addRow(separator)

    def _combo(self, values, key, default):
        """Populate a settings combo and select its saved value."""
        combo = QComboBox()
        for label, value in values:
            combo.addItem(label, value)
        combo.setCurrentIndex(max(0, combo.findData(self.settings.value(key, default, type=str))))
        return combo

    def _choose_folder(self):
        """Open the folder picker and copy the chosen path into the form."""
        text = self.folder.text().strip()
        entered = Path(os.path.expanduser(text))
        initial = entered if text and entered.is_dir() else dialog_directory(self.settings, "acquisition/directory")
        selected, _ = choose_file(self, tr("Choose an acquisition folder"), initial, directory=True)
        if selected:
            self.folder.setText(selected)

    def _update_preview(self):
        """Show the filename generated by the current template and file format."""
        try:
            filename = acquisition_filename(self.template.text(), self.file_format.currentData(), datetime.now())
        except ValueError as exc:
            self.preview.setText(str(exc))
        else:
            self.preview.setText(filename)

    def _save(self):
        """Validate the form, persist the settings and apply the theme."""
        folder = self.folder.text().strip()
        if not folder:
            MessageBox.warning(self, tr("Settings"), tr("Select or enter an output folder."))
            self.folder.setFocus()
            return
        try:
            acquisition_filename(self.template.text(), self.file_format.currentData(), datetime.now())
        except ValueError as exc:
            MessageBox.warning(self, tr("Settings"), str(exc))
            self.template.setFocus()
            return
        separator = self.clipboard.text()
        if len(separator) != 1 or separator in ('"', "\r", "\n", "\0"):
            MessageBox.warning(self, tr("Invalid separator"), tr("Enter one CSV separator character."))
            self.clipboard.setFocus()
            return
        self.settings.setValue("interface/language", self.language.currentData())
        self.settings.setValue("interface/theme", self.theme.currentData())
        self.settings.setValue(FONT_SIZE_KEY, self.font_size.value())
        self.settings.setValue("acquisition/directory", str(Path(os.path.expanduser(folder)).absolute()))
        self.settings.setValue("acquisition/filename_template", self.template.text().strip())
        self.settings.setValue("acquisition/format", self.file_format.currentData())
        self.settings.setValue("acquisition/decimal_separator", self.decimal.currentData())
        self.settings.setValue("clipboard/csv_separator", separator)
        apply_theme(QApplication.instance(), self.theme.currentData())
        self.accept()

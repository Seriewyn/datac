from datetime import datetime
from email.errors import MessageError
import os
from pathlib import Path

from PySide6.QtCore import QEvent, QThreadPool, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from acquisition.alarm_email import AlarmEmailJob, AlarmEmailSettings
from acquisition.files import (
    CHANNEL_TIMESTAMPS_KEY, DEFAULT_MULTI_FILENAME, DEFAULT_MULTI_FOLDER, MULTI_FILENAME_KEY, MULTI_FOLDER_KEY,
    acquisition_filename, acquisition_name, acquisition_template,
)
from ui.appearance import action_icon, apply_theme
from ui.file_dialog import choose_file
from ui.file_icons import file_dialog_icon
from localization import tr
from ui.messages import MessageBox
from preferences import (
    ALARM_EMAIL_DELAY_KEY, ALARMS_ENABLED_KEY, EXPORT_ALARMS_KEY, FONT_SIZE_KEY, MAX_FONT_SIZE,
    MIN_FONT_SIZE, dialog_directory, interface_font_size,
)


class SettingsDialog(QDialog):
    """Edit interface and acquisition preferences in one dialog."""
    def __init__(self, settings, parent=None):
        """Load saved values, build the settings form and show a filename preview."""
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle(tr("Settings"))
        self.setMinimumWidth(660)
        layout = QVBoxLayout(self)
        self.resize(760, 740)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        layout.addWidget(scroll)
        fields = QWidget()
        scroll.setWidget(fields)
        form = QFormLayout(fields)
        form.setContentsMargins(10, 8, 10, 8)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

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
        self.multi_folder = QLineEdit(settings.value(MULTI_FOLDER_KEY, DEFAULT_MULTI_FOLDER, type=str))
        form.addRow(tr("Folder template for multiple instruments"), self.multi_folder)
        self.multi_filename = QLineEdit(settings.value(MULTI_FILENAME_KEY, DEFAULT_MULTI_FILENAME, type=str))
        form.addRow(tr("Filename template for multiple instruments"), self.multi_filename)
        aid = QLabel(tr(
            "Naming codes: %d day, %M month, %A four-digit year, %a two-digit year, %h hour, "
            "%m minute, %s second, %% percent sign."
        ))
        aid.setText(aid.text() + " " + tr("Use %c for the instrument name in filenames for multiple instruments."))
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
        self.channel_timestamps = QCheckBox()
        self.channel_timestamps.setChecked(settings.value(CHANNEL_TIMESTAMPS_KEY, False, type=bool))
        form.addRow(tr("Timestamp each sensor"), self.channel_timestamps)
        form.labelForField(self.channel_timestamps).setBuddy(self.channel_timestamps)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview.setStyleSheet("QLabel { background: palette(alternate-base); padding: 8px; border-radius: 4px; }")
        form.addRow(tr("Preview"), self.preview)
        self._add_separator(form)
        self.alarms_enabled = QCheckBox()
        self.alarms_enabled.setChecked(settings.value(ALARMS_ENABLED_KEY, False, type=bool))
        alarm_label = QLabel(tr("Enable alarms"))
        alarm_label.setBuddy(self.alarms_enabled)
        self.alarms_enabled.setAccessibleName(alarm_label.text())
        form.addRow(alarm_label, self.alarms_enabled)

        self.export_alarms = QCheckBox()
        self.export_alarms.setChecked(settings.value(EXPORT_ALARMS_KEY, False, type=bool))
        form.addRow(tr("Include alarms in exports"), self.export_alarms)
        export_label = form.labelForField(self.export_alarms)
        for widget in (self.export_alarms, export_label):
            widget.setEnabled(self.alarms_enabled.isChecked())
            self.alarms_enabled.toggled.connect(widget.setEnabled)

        self._add_separator(form)
        mail = AlarmEmailSettings.load(settings)
        self.recipient = QLineEdit(mail.recipient)
        self.test_mail = QPushButton(tr("Test"))
        self.test_mail.clicked.connect(self._send_test_email)
        self.test_mail_job = None
        email_row = QWidget()
        email_layout = QHBoxLayout(email_row)
        email_layout.setContentsMargins(0, 0, 0, 0)
        email_layout.addWidget(self.recipient, stretch=1)
        email_layout.addWidget(self.test_mail)
        self.smtp_host = QLineEdit(mail.host)
        self.smtp_port = QSpinBox()
        self.smtp_port.setRange(1, 65535)
        self.smtp_port.setValue(mail.port)
        self.smtp_sender = QLineEdit(mail.sender)
        self.smtp_username = QLineEdit(mail.username)
        self.smtp_password = QLineEdit(mail.password)
        self.smtp_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.smtp_password.setToolTip(tr("Kept in memory until Datac closes."))
        self.email_delay = QSpinBox()
        self.email_delay.setRange(0, 1440)
        self.email_delay.setSuffix(" min")
        self.email_delay.setValue(settings.value(ALARM_EMAIL_DELAY_KEY, 30, type=int))
        form.addRow(tr("Email address"), email_row)
        email_label = form.labelForField(email_row)
        email_label.setBuddy(self.recipient)

        self.advanced_email = QToolButton()
        self.advanced_email.setText(tr("Advanced options"))
        self.advanced_email.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_email.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_email.setCheckable(True)
        form.addRow(self.advanced_email, QWidget())
        form.setAlignment(self.advanced_email, form.labelAlignment())
        self.email_options = QWidget()
        advanced_form = QFormLayout(self.email_options)
        advanced_form.setContentsMargins(0, 0, 0, 0)
        for label, field in (
            ("SMTP server", self.smtp_host), ("SMTP port", self.smtp_port),
            ("SMTP sender", self.smtp_sender), ("SMTP username", self.smtp_username),
            ("SMTP password (session only)", self.smtp_password),
            ("Minimum time between emails", self.email_delay),
        ):
            advanced_form.addRow(tr(label), field)
        form.addRow(self.email_options)
        self.email_options.hide()
        self.advanced_email.toggled.connect(self._show_advanced_email)
        for widget in (email_row, email_label, self.advanced_email, self.email_options):
            widget.setEnabled(self.alarms_enabled.isChecked())
            self.alarms_enabled.toggled.connect(widget.setEnabled)
        self._add_separator(form)

        self.clipboard = QLineEdit(settings.value("clipboard/csv_separator", ";", type=str))
        self.clipboard.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clipboard.setFixedWidth(self.clipboard.fontMetrics().maxWidth() + 24)
        form.addRow(tr("Clipboard CSV separator (one character)"), self.clipboard)

        for field in (folder_row, self.template, self.multi_folder, self.multi_filename, self.preview, email_row):
            policy = field.sizePolicy()
            policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
            field.setSizePolicy(policy)
        for field in (self.folder, self.template, self.multi_folder, self.multi_filename, self.recipient):
            field.setMinimumHeight(field.fontMetrics().height() + 12)

        self.apply_button = QPushButton(tr("Apply"))
        self.apply_button.setDefault(True)
        self.apply_button.setIcon(action_icon(self.palette(), "check"))
        self.apply_button.clicked.connect(self._save)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(self.apply_button)
        layout.addLayout(actions)
        for field in (self.template, self.multi_folder, self.multi_filename):
            field.textChanged.connect(self._update_preview)
        self.file_format.currentIndexChanged.connect(self._update_preview)
        self.file_format.currentIndexChanged.connect(self._warn_xlsx_recording)
        self._update_preview()

    def _mail_settings(self):
        return AlarmEmailSettings(
            self.recipient.text().strip(), self.smtp_host.text().strip(), self.smtp_port.value(),
            self.smtp_sender.text().strip(), self.smtp_username.text().strip(), self.smtp_password.text(),
        )

    def _show_advanced_email(self, expanded):
        self.advanced_email.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.email_options.setVisible(expanded)

    def _show_smtp_settings(self, config):
        self.smtp_host.setText(config.host)
        self.smtp_port.setValue(config.port)
        self.smtp_username.setText(config.username)

    def _send_test_email(self):
        try:
            config = self._mail_settings().for_test()
        except (ValueError, MessageError):
            MessageBox.warning(self, tr("Email"), tr("Enter a valid email address first."))
            return
        if config.username and not config.authentication_password():
            self._show_smtp_settings(config)
            self.advanced_email.setChecked(True)
            MessageBox.warning(
                self, tr("Email"),
                tr("Enter the sending account’s SMTP or app password in Advanced options."),
            )
            self.smtp_password.setFocus()
            return
        self.test_mail.setEnabled(False)
        self.recipient.setReadOnly(True)
        self.email_options.setEnabled(False)
        self.test_mail_job = AlarmEmailJob(
            config, tr("Datac alarm test"), tr("This is an automatic test email from Datac."),
        )
        self.test_mail_job.result.finished.connect(self._test_email_finished)
        QThreadPool.globalInstance().start(self.test_mail_job)

    def _test_email_finished(self, success):
        config = self.test_mail_job.settings
        self.test_mail_job = None
        self.test_mail.setEnabled(True)
        self.recipient.setReadOnly(False)
        self.email_options.setEnabled(self.alarms_enabled.isChecked())
        if not self.isVisible():
            return
        if success:
            self._show_smtp_settings(config)
            MessageBox.information(self, tr("Email"), tr("An automatic test email was sent."))
        else:
            if config.username:
                self._show_smtp_settings(config)
            self.advanced_email.setChecked(True)
            MessageBox.warning(self, tr("Email"), tr("Email could not be sent. Check the SMTP settings."))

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
            timestamp = datetime.now()
            file_format = self.file_format.currentData()
            filename = acquisition_filename(self.template.text(), file_format, timestamp)
            folder = acquisition_name(self.multi_folder.text(), timestamp)
            multi_filename = acquisition_filename(self.multi_filename.text(), file_format, timestamp, "MY12345678")
        except ValueError as exc:
            self.preview.setText(str(exc))
        else:
            self.preview.setText(f"{filename}\n{folder}/{multi_filename}")

    def _save(self):
        """Validate the form, persist the settings and apply the theme."""
        folder = self.folder.text().strip()
        if not folder:
            MessageBox.warning(self, tr("Settings"), tr("Select or enter an output folder."))
            self.folder.setFocus()
            return
        try:
            timestamp = datetime.now()
            file_format = self.file_format.currentData()
            acquisition_filename(self.template.text(), file_format, timestamp)
            acquisition_name(self.multi_folder.text(), timestamp)
            acquisition_filename(self.multi_filename.text(), file_format, timestamp, "MY12345678")
        except ValueError as exc:
            MessageBox.warning(self, tr("Settings"), str(exc))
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
        self.settings.setValue(MULTI_FOLDER_KEY, self.multi_folder.text().strip())
        self.settings.setValue(MULTI_FILENAME_KEY, self.multi_filename.text().strip())
        self.settings.setValue("acquisition/format", self.file_format.currentData())
        self.settings.setValue(CHANNEL_TIMESTAMPS_KEY, self.channel_timestamps.isChecked())
        self.settings.setValue("clipboard/csv_separator", separator)
        self.settings.setValue(ALARMS_ENABLED_KEY, self.alarms_enabled.isChecked())
        self.settings.setValue(EXPORT_ALARMS_KEY, self.export_alarms.isChecked())
        self.settings.setValue(ALARM_EMAIL_DELAY_KEY, self.email_delay.value())
        self._mail_settings().save(self.settings)
        apply_theme(QApplication.instance(), self.theme.currentData())
        self.accept()

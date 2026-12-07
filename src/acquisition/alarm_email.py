"""Submit Datac alarm messages to a configured or detected SMTP relay."""

from dataclasses import dataclass, field, replace
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
import os
import re
import smtplib
import ssl

from PySide6.QtCore import QObject, QRunnable, Signal


_session_passwords: dict[tuple[str, str], str] = {}


@dataclass(frozen=True)
class AlarmEmailSettings:
    recipient: str
    host: str
    port: int
    sender: str
    username: str
    password: str = field(default="", repr=False)

    def authentication_password(self):
        return self.password or os.getenv("DATAC_SMTP_PASSWORD", "")

    def for_test(self):
        """Use the manual relay, a provider preset, or the domain's conventional relay."""
        recipient = Address(addr_spec=self.recipient)
        sender = Address(addr_spec=self.sender) if self.sender else recipient
        domain = sender.domain.encode("idna").decode("ascii").lower()
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+", domain):
            raise ValueError("Invalid email domain")
        if self.host:
            return self
        presets = {
            "gmail.com": ("smtp.gmail.com", 465),
            "googlemail.com": ("smtp.gmail.com", 465),
            "icloud.com": ("smtp.mail.me.com", 587),
            "me.com": ("smtp.mail.me.com", 587),
            "mac.com": ("smtp.mail.me.com", 587),
            "yahoo.com": ("smtp.mail.yahoo.com", 465),
            "yahoo.fr": ("smtp.mail.yahoo.com", 465),
        }
        if domain in presets:
            host, port = presets[domain]
            return replace(self, host=host, port=port, username=self.username or sender.addr_spec)
        return replace(self, host=f"smtp.{domain}", port=587, username="")

    @classmethod
    def load(cls, settings):
        config = cls(
            settings.value("alarms/email", "", type=str),
            settings.value("alarms/smtp_host", "", type=str),
            settings.value("alarms/smtp_port", 587, type=int),
            settings.value("alarms/smtp_sender", "", type=str),
            settings.value("alarms/smtp_username", "", type=str),
        )
        return replace(config, password=_session_passwords.get((config.host, config.username), ""))

    def save(self, settings):
        settings.setValue("alarms/email", self.recipient)
        settings.setValue("alarms/smtp_host", self.host)
        settings.setValue("alarms/smtp_port", self.port)
        settings.setValue("alarms/smtp_sender", self.sender)
        settings.setValue("alarms/smtp_username", self.username)
        key = (self.host, self.username)
        if self.password:
            _session_passwords[key] = self.password
        else:
            _session_passwords.pop(key, None)


class MailResult(QObject):
    finished = Signal(bool)


class AlarmEmailJob(QRunnable):
    """Send via TLS off the GUI and acquisition threads."""

    def __init__(self, settings, subject, body):
        super().__init__()
        self.settings = settings
        self.subject = subject
        self.body = body
        self.result = MailResult()

    def run(self):
        config = self.settings
        try:
            message = EmailMessage()
            message["From"] = Address(addr_spec=config.sender or config.recipient)
            message["To"] = Address(addr_spec=config.recipient)
            message["Subject"] = self.subject
            message.set_content(self.body)
            context = ssl.create_default_context()
            if config.port == 465:
                connection = smtplib.SMTP_SSL(config.host, config.port, timeout=10, context=context)
            else:
                connection = smtplib.SMTP(config.host, config.port, timeout=10)
            with connection:
                if config.port != 465:
                    connection.starttls(context=context)
                if config.username:
                    connection.login(config.username, config.authentication_password())
                connection.send_message(message)
        except (OSError, ValueError, KeyError, MessageError):
            self.result.finished.emit(False)
        else:
            self.result.finished.emit(True)

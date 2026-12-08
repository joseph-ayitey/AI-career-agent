"""System email: verification and password reset links. Runs in the worker only.

Never used for anything the candidate writes; those go out from their own mailbox
(services/outbox.py) after they approve them.
"""

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol

from app.config import get_settings

log = logging.getLogger(__name__)


@dataclass
class Mail:
    to: str
    subject: str
    text: str


class Mailer(Protocol):
    def send(self, mail: Mail) -> None: ...


class MailerNotConfigured(Exception):
    pass


class SmtpMailer:
    def send(self, mail: Mail) -> None:
        s = get_settings()
        msg = EmailMessage()
        msg["From"] = s.mail_from
        msg["To"] = mail.to
        msg["Subject"] = mail.subject
        msg.set_content(mail.text)
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            if s.smtp_starttls:
                smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password or "")
            smtp.send_message(msg)


class LogMailer:
    """Development without SMTP: the email goes to the worker log so links can be used."""

    def send(self, mail: Mail) -> None:
        log.warning(
            "Email not sent (no SMTP_HOST). To: %s\n%s\n\n%s", mail.to, mail.subject, mail.text
        )


class MemoryMailer:
    """For tests."""

    def __init__(self) -> None:
        self.sent: list[Mail] = []

    def send(self, mail: Mail) -> None:
        self.sent.append(mail)


def get_mailer() -> Mailer:
    s = get_settings()
    if s.smtp_host:
        return SmtpMailer()
    if s.environment == "production":
        raise MailerNotConfigured("SMTP_HOST is required in production")
    return LogMailer()

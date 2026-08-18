"""SMTP via aiosmtplib.

Mailpit locally, Resend in production — the only difference is host, port,
credentials and TLS. (Nodemailer's Python counterpart; there is no Node here.)
"""

import logging
from email.message import EmailMessage

import aiosmtplib

from app.adapters.email.base import Email, Mailer
from app.core.config import settings

log = logging.getLogger(__name__)


class SMTPMailer(Mailer):
    async def send(self, email: Email) -> None:
        # In staging every message goes to one inbox, so a copy of production
        # data cannot email the people in it.
        recipient = settings.email_sandbox_redirect or email.to

        message = EmailMessage()
        message["From"] = settings.email_from
        message["To"] = recipient
        message["Subject"] = email.subject
        # Configured but never previously applied, which made "reply to this
        # email" in the deletion notice a promise nothing could keep.
        if settings.email_reply_to:
            message["Reply-To"] = settings.email_reply_to
        message.set_content(email.text)
        if email.html:
            message.add_alternative(email.html, subtype="html")

        await aiosmtplib.send(
            message,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username or None,
            password=settings.smtp_password or None,
            start_tls=settings.smtp_use_tls,
        )
        log.info("email sent to %s: %s", recipient, email.subject)


class ConsoleMailer(Mailer):
    """Prints instead of sending. Used in tests."""

    def __init__(self) -> None:
        self.outbox: list[Email] = []

    async def send(self, email: Email) -> None:
        self.outbox.append(email)
        log.info("[email] to=%s subject=%s\n%s", email.to, email.subject, email.text)

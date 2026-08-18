from functools import lru_cache

from app.adapters.email.base import Mailer
from app.core.config import settings


@lru_cache
def get_mailer() -> Mailer:
    from app.adapters.email.smtp import ConsoleMailer, SMTPMailer

    return SMTPMailer() if settings.email_backend == "smtp" else ConsoleMailer()

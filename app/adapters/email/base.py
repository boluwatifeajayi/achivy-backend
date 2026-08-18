from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(slots=True)
class Email:
    to: str
    subject: str
    text: str
    html: str | None = None


class Mailer(ABC):
    @abstractmethod
    async def send(self, email: Email) -> None: ...

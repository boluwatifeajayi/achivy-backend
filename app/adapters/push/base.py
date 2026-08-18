from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(slots=True)
class PushMessage:
    to: str
    title: str
    body: str
    data: dict = field(default_factory=dict)
    badge: int | None = None


class PushSender(ABC):
    @abstractmethod
    async def send(self, messages: list[PushMessage]) -> None: ...

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(slots=True)
class StoredObject:
    path: str
    url: str


class Storage(ABC):
    """Object storage. One interface so the local emulator and real GCS are
    interchangeable — in practice the GCS adapter serves both, and this exists
    for tests that should not need a container."""

    @abstractmethod
    async def put(
        self, path: str, data: bytes, content_type: str, cache_control: str | None = None
    ) -> StoredObject: ...

    @abstractmethod
    async def delete(self, path: str) -> None: ...

    @abstractmethod
    async def exists(self, path: str) -> bool: ...

    @abstractmethod
    def url_for(self, path: str) -> str: ...

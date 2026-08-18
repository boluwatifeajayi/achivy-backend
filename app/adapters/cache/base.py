from abc import ABC, abstractmethod
from typing import Any


class Cache(ABC):
    """Small key/value surface — enough for rate limits and short-lived state.

    In-process today because Cloud Run runs one or two instances; the Redis
    implementation drops in when that stops being true. See
    docs/access-and-secrets.md section 5.
    """

    @abstractmethod
    async def get(self, key: str) -> Any | None: ...

    @abstractmethod
    async def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None: ...

    @abstractmethod
    async def delete(self, key: str) -> None: ...

    @abstractmethod
    async def incr(self, key: str, ttl_seconds: int) -> int: ...

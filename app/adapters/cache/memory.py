import time
from typing import Any

from app.adapters.cache.base import Cache


class MemoryCache(Cache):
    def __init__(self) -> None:
        self._store: dict[str, tuple[Any, float | None]] = {}

    def _live(self, key: str) -> tuple[Any, float | None] | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        _, expires = entry
        if expires is not None and expires < time.monotonic():
            self._store.pop(key, None)
            return None
        return entry

    async def get(self, key: str) -> Any | None:
        entry = self._live(key)
        return entry[0] if entry else None

    async def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        expires = time.monotonic() + ttl_seconds if ttl_seconds else None
        self._store[key] = (value, expires)

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)

    async def incr(self, key: str, ttl_seconds: int) -> int:
        entry = self._live(key)
        if entry is None:
            self._store[key] = (1, time.monotonic() + ttl_seconds)
            return 1
        value, expires = entry
        self._store[key] = (value + 1, expires)
        return value + 1

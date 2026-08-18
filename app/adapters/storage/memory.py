"""In-memory storage for tests — no container, no network."""

from app.adapters.storage.base import Storage, StoredObject
from app.core.config import settings


class MemoryStorage(Storage):
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def url_for(self, path: str) -> str:
        return f"{settings.media_cdn_base_url.rstrip('/')}/{path.lstrip('/')}"

    async def put(
        self, path: str, data: bytes, content_type: str, cache_control: str | None = None
    ) -> StoredObject:
        self.objects[path] = (data, content_type)
        return StoredObject(path=path, url=self.url_for(path))

    async def delete(self, path: str) -> None:
        self.objects.pop(path, None)

    async def exists(self, path: str) -> bool:
        return path in self.objects

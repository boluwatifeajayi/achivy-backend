"""Google Cloud Storage.

The same adapter runs against fake-gcs-server locally and real GCS in
production — only GCS_API_ENDPOINT differs. That is deliberate: an adapter that
is only exercised in production is an adapter you find out about in production.

The client is synchronous, so calls run in a thread to avoid blocking the loop.
"""

import asyncio
import logging

from google.api_core.exceptions import Conflict, NotFound
from google.auth.credentials import AnonymousCredentials
from google.cloud import storage

from app.adapters.storage.base import Storage, StoredObject
from app.core.config import settings

log = logging.getLogger(__name__)

IMMUTABLE = "public, max-age=31536000, immutable"


class GCSStorage(Storage):
    def __init__(self, bucket_name: str, api_endpoint: str = "", project: str = "") -> None:
        self.bucket_name = bucket_name
        if api_endpoint:
            # Local emulator: no credentials exist and none are wanted.
            self._client = storage.Client(
                project=project or "local",
                credentials=AnonymousCredentials(),
                client_options={"api_endpoint": api_endpoint},
            )
        else:
            # Cloud Run: the runtime service account is picked up automatically.
            self._client = storage.Client(project=project or None)

    def _bucket(self):
        return self._client.bucket(self.bucket_name)

    def ensure_bucket(self) -> None:
        """Create the bucket if missing. A no-op in production, where the
        bucket is provisioned once and the runtime SA cannot create buckets."""
        try:
            self._client.create_bucket(self.bucket_name)
            log.info("created bucket %s", self.bucket_name)
        except Conflict:
            pass
        except Exception as exc:  # pragma: no cover - permissions in prod
            log.debug("ensure_bucket skipped: %s", exc)

    def url_for(self, path: str) -> str:
        return f"{settings.media_cdn_base_url.rstrip('/')}/{path.lstrip('/')}"

    async def put(
        self, path: str, data: bytes, content_type: str, cache_control: str | None = IMMUTABLE
    ) -> StoredObject:
        def _put() -> None:
            blob = self._bucket().blob(path)
            if cache_control:
                blob.cache_control = cache_control
            blob.upload_from_string(data, content_type=content_type)

        await asyncio.to_thread(_put)
        return StoredObject(path=path, url=self.url_for(path))

    async def delete(self, path: str) -> None:
        def _delete() -> None:
            try:
                self._bucket().blob(path).delete()
            except NotFound:
                pass  # deleting something already gone is a success

        await asyncio.to_thread(_delete)

    async def exists(self, path: str) -> bool:
        return await asyncio.to_thread(lambda: self._bucket().blob(path).exists())

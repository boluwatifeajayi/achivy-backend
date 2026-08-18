from functools import lru_cache

from app.adapters.storage.base import Storage
from app.core.config import settings


@lru_cache
def get_storage() -> Storage:
    if settings.storage_backend == "memory":
        from app.adapters.storage.memory import MemoryStorage

        return MemoryStorage()

    from app.adapters.storage.gcs import GCSStorage

    return GCSStorage(
        bucket_name=settings.gcs_media_bucket,
        api_endpoint=settings.gcs_api_endpoint,
        project=settings.google_cloud_project,
    )

from functools import lru_cache

from app.adapters.cache.base import Cache
from app.core.config import settings


@lru_cache
def get_cache() -> Cache:
    if settings.cache_backend == "redis":  # pragma: no cover - not used on the free tier
        from app.adapters.cache.redis import RedisCache

        return RedisCache(settings.redis_url)

    from app.adapters.cache.memory import MemoryCache

    return MemoryCache()

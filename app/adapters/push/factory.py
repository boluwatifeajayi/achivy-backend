from functools import lru_cache

from app.adapters.push.base import PushSender
from app.core.config import settings


@lru_cache
def get_push_sender() -> PushSender:
    if settings.push_backend == "expo":
        from app.adapters.push.expo import ExpoPushSender

        return ExpoPushSender()

    from app.adapters.push.console import ConsolePushSender

    return ConsolePushSender()

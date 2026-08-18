"""In-process domain events.

Completion writes a notification; the notification module needs to read posts;
posts are written by completion. Rather than let those import each other in a
circle, a module emits an event and interested modules subscribe at startup.

This is also the seam where work moves off the request path later: today a
handler runs inline, tomorrow it enqueues.
"""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

Handler = Callable[["Event"], Awaitable[None]]


@dataclass(slots=True)
class Event:
    name: str
    payload: dict[str, Any]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, name: str, handler: Handler) -> None:
        self._handlers[name].append(handler)

    def on(self, name: str) -> Callable[[Handler], Handler]:
        def decorator(handler: Handler) -> Handler:
            self.subscribe(name, handler)
            return handler

        return decorator

    async def emit(self, name: str, **payload: Any) -> None:
        """Handlers run concurrently. A failing handler is logged, never
        raised — a notification that could not be written must not roll back
        the completion that caused it."""
        handlers = self._handlers.get(name, [])
        if not handlers:
            return

        event = Event(name=name, payload=payload)
        results = await asyncio.gather(*(h(event) for h in handlers), return_exceptions=True)
        for handler, result in zip(handlers, results, strict=True):
            if isinstance(result, Exception):
                log.exception(
                    "event handler failed",
                    extra={
                        "extra_fields": {
                            "event": name,
                            "handler": getattr(handler, "__name__", str(handler)),
                        }
                    },
                    exc_info=result,
                )


bus = EventBus()

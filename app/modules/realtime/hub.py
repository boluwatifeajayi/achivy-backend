"""In-process pub/sub for WebSocket channels.

In-process is correct while Cloud Run is pinned to one or two instances: with
one process there is no fan-out problem to solve. The interface is the seam —
swapping to Redis when instances exceed one is a new Hub implementation, not a
change to the endpoint.
"""

import asyncio
import logging
from collections import defaultdict
from typing import Any, Protocol

log = logging.getLogger(__name__)


class Subscriber(Protocol):
    async def deliver(self, channel: str, payload: dict[str, Any]) -> None: ...


class Hub:
    def __init__(self) -> None:
        self._channels: dict[str, set[Subscriber]] = defaultdict(set)

    def subscribe(self, channel: str, subscriber: Subscriber) -> None:
        self._channels[channel].add(subscriber)

    def unsubscribe(self, channel: str, subscriber: Subscriber) -> None:
        listeners = self._channels.get(channel)
        if not listeners:
            return
        listeners.discard(subscriber)
        if not listeners:
            # Empty sets would accumulate one per conversation ever opened.
            self._channels.pop(channel, None)

    def drop(self, subscriber: Subscriber) -> None:
        """Remove a disconnected socket from every channel it was in."""
        for channel in list(self._channels):
            self.unsubscribe(channel, subscriber)

    def subscriber_count(self, channel: str) -> int:
        return len(self._channels.get(channel, ()))

    @property
    def channels(self) -> list[str]:
        return sorted(self._channels)

    async def publish(self, channel: str, payload: dict[str, Any]) -> int:
        """Deliver to everyone listening. A dead socket must not stop the rest."""
        listeners = list(self._channels.get(channel, ()))
        if not listeners:
            return 0

        results = await asyncio.gather(
            *(s.deliver(channel, payload) for s in listeners), return_exceptions=True
        )
        for subscriber, result in zip(listeners, results, strict=True):
            if isinstance(result, Exception):
                log.debug("dropping unreachable subscriber: %s", result)
                self.drop(subscriber)
        return len(listeners)


hub = Hub()


def conversation_channel(conversation_id: str) -> str:
    return f"conversation:{conversation_id}"


def climb_channel(climb_id: str) -> str:
    return f"climb:{climb_id}"

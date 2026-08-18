"""Bridge domain events onto WebSocket channels.

The same events that produce notifications also drive the two live surfaces,
so nothing new has to be emitted — realtime is another listener.
"""

import logging

from app.core.events import Event, bus
from app.modules.realtime.hub import climb_channel, conversation_channel, hub

log = logging.getLogger(__name__)


@bus.on("message.sent")
async def _message_sent(event: Event) -> None:
    await hub.publish(
        conversation_channel(event.payload["conversation_id"]),
        {
            "type": "message",
            "messageId": event.payload["message_id"],
            "senderId": event.payload["sender_id"],
        },
    )


@bus.on("climb.logged")
async def _climb_logged(event: Event) -> None:
    """When a partner logs while you have the climb open, the bar should move."""
    await hub.publish(
        climb_channel(event.payload["climb_id"]),
        {
            "type": "climb_progress",
            "climbId": event.payload["climb_id"],
            "actorId": event.payload["actor_id"],
        },
    )


def register() -> None:
    log.debug("realtime subscribers registered")

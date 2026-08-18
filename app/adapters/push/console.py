"""Development push sender: records payloads, sends nothing.

There is no Expo emulator, so this is the one adapter whose production
counterpart cannot be exercised locally. Keeping the payload construction in
shared code means only the transport is untested, not the logic.
"""

import logging

from app.adapters.push.base import PushMessage, PushSender

log = logging.getLogger(__name__)


class ConsolePushSender(PushSender):
    def __init__(self) -> None:
        self.sent: list[PushMessage] = []

    async def send(self, messages: list[PushMessage]) -> None:
        for message in messages:
            self.sent.append(message)
            log.info(
                "[push] to=%s title=%r body=%r data=%s",
                message.to,
                message.title,
                message.body,
                message.data,
            )

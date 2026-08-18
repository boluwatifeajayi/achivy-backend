"""Expo push transport. Written, not wired up — PUSH_BACKEND stays 'console'
until there is a real device build to send to."""

import logging

import httpx

from app.adapters.push.base import PushMessage, PushSender
from app.core.config import settings

log = logging.getLogger(__name__)

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
BATCH_SIZE = 100


class ExpoPushSender(PushSender):
    def __init__(self, access_token: str = "") -> None:
        self.access_token = access_token

    async def send(self, messages: list[PushMessage]) -> None:
        if not settings.push_enabled or not messages:
            return

        headers = {"accept": "application/json", "content-type": "application/json"}
        if self.access_token:
            headers["authorization"] = f"Bearer {self.access_token}"

        async with httpx.AsyncClient(timeout=10) as client:
            for start in range(0, len(messages), BATCH_SIZE):
                batch = messages[start : start + BATCH_SIZE]
                payload = [
                    {
                        "to": m.to,
                        "title": m.title,
                        "body": m.body,
                        "data": m.data,
                        **({"badge": m.badge} if m.badge is not None else {}),
                    }
                    for m in batch
                ]
                response = await client.post(EXPO_PUSH_URL, json=payload, headers=headers)
                response.raise_for_status()
                # Receipt ids come back here; polling them is what tells us a
                # token is dead. That job lands with the notifications module.
                log.info("expo push accepted %d messages", len(batch))

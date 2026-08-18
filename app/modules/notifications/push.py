"""Push payload construction.

Deliberately separate from delivery. The payload logic is exercised in tests;
only the transport is untested, and PUSH_BACKEND stays "console" so nothing
leaves the process.
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.push import PushMessage, get_push_sender
from app.core.config import settings
from app.modules.notifications.models import Notification
from app.modules.notifications.service import TOGGLE_FOR_TYPE, unread_count
from app.modules.users.models import PushToken, UserSettings

log = logging.getLogger(__name__)


async def is_allowed(session: AsyncSession, user_id: str, type_: str) -> bool:
    """Toggles are enforced here, before sending.

    Filtering on the client is too late: the notification has already buzzed
    the phone by then.
    """
    prefs = await session.get(UserSettings, user_id)
    if prefs is None:
        return True
    if not prefs.push_enabled:
        return False

    toggle = TOGGLE_FOR_TYPE.get(type_)
    return True if toggle is None else bool(getattr(prefs, toggle, True))


def build(notification: Notification, title: str, body: str, badge: int) -> list[PushMessage]:
    """Every payload carries the routing pair, so a cold tap from a locked
    phone lands on the right screen rather than the feed."""
    return [
        PushMessage(
            to="",
            title=title,
            body=body,
            data={
                "type": notification.type,
                "targetType": notification.target_type,
                "targetId": notification.target_id,
            },
            badge=badge,
        )
    ]


async def dispatch(session: AsyncSession, notification: Notification, title: str, body: str) -> int:
    """Returns how many device tokens were targeted. Sends nothing while
    PUSH_BACKEND is "console"."""
    if not await is_allowed(session, notification.user_id, notification.type):
        log.debug("push suppressed by settings: %s", notification.type)
        return 0

    tokens = list(
        (
            await session.execute(
                select(PushToken.token).where(PushToken.user_id == notification.user_id)
            )
        ).scalars()
    )
    if not tokens:
        return 0

    badge = await unread_count(session, notification.user_id)
    template = build(notification, title, body, badge)[0]
    messages = [
        PushMessage(
            to=token,
            title=template.title,
            body=template.body,
            data=template.data,
            badge=template.badge,
        )
        for token in tokens
    ]

    if not settings.push_enabled:
        # Recorded, not sent. There is no Expo emulator, so this is the one
        # place where dev and production genuinely differ.
        log.info("push suppressed (PUSH_ENABLED=false): %d message(s)", len(messages))

    await get_push_sender().send(messages)
    return len(messages)

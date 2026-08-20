"""Event handlers that turn domain events into notifications.

This is why the event bus exists: completion writes a post, the notification
module reads posts, and notifications are written by completion. Going through
the bus keeps that from being an import cycle, and keeps every module unaware
of who is listening.
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import Event, bus
from app.modules.notifications import push as push_service
from app.modules.notifications import service
from app.modules.notifications.models import Notification
from app.modules.users.models import User

log = logging.getLogger(__name__)

FOLLOWER_FANOUT_LIMIT = 200


async def _first_name(session: AsyncSession, user_id: str | None) -> str:
    user = await session.get(User, user_id) if user_id else None
    return (user.name.split(" ")[0] if user and user.name else None) or "Someone"


async def _push_once(
    session: AsyncSession, notification: Notification | None, title: str, body: str
) -> None:
    """Sends at most once per collapse bucket — a 5th like on the same post
    today must not buzz the phone a 5th time. `notify()` marks whether it
    created a new row or collapsed into an existing one; only the former
    pushes."""
    if notification is None or not getattr(notification, "is_new", False):
        return
    await push_service.dispatch(session, notification, title=title, body=body)


@bus.on("post.reacted")
async def _post_reacted(event: Event) -> None:
    session = event.payload["session"]
    notification = await service.notify(
        session,
        recipient_id=event.payload["author_id"],
        actor_id=event.payload["actor_id"],
        type_="post_reaction",
        target_type="post",
        target_id=event.payload["post_id"],
        target_title=event.payload.get("title"),
    )
    name = await _first_name(session, event.payload["actor_id"])
    await _push_once(
        session,
        notification,
        title=f"{name} reacted to your post",
        body=event.payload.get("title") or "Tap to see it.",
    )


@bus.on("post.commented")
async def _post_commented(event: Event) -> None:
    session = event.payload["session"]
    notification = await service.notify(
        session,
        recipient_id=event.payload["author_id"],
        actor_id=event.payload["actor_id"],
        type_="post_comment",
        target_type="post",
        target_id=event.payload["post_id"],
        target_title=event.payload.get("title"),
    )
    name = await _first_name(session, event.payload["actor_id"])
    await _push_once(
        session,
        notification,
        title=f"{name} commented on your post",
        body=event.payload.get("title") or "Tap to read it.",
    )


@bus.on("user.followed")
async def _user_followed(event: Event) -> None:
    session = event.payload["session"]
    notification = await service.notify(
        session,
        recipient_id=event.payload["target_id"],
        actor_id=event.payload["actor_id"],
        type_="new_follower",
        target_type="user",
        target_id=event.payload["actor_id"],
    )
    name = await _first_name(session, event.payload["actor_id"])
    await _push_once(
        session,
        notification,
        title="New follower",
        body=f"{name} started following you.",
    )


@bus.on("user.nudged")
async def _user_nudged(event: Event) -> None:
    session = event.payload["session"]
    notification = await service.notify(
        session,
        recipient_id=event.payload["target_id"],
        actor_id=event.payload["actor_id"],
        type_="nudge_received",
        target_type="user",
        target_id=event.payload["actor_id"],
    )
    name = await _first_name(session, event.payload["actor_id"])
    await _push_once(
        session, notification, title=f"{name} nudged you", body="Someone thinks you're slipping."
    )


@bus.on("task.completed")
async def _task_completed(event: Event) -> None:
    """Fan out to followers, and tell the user about their own badges."""
    from sqlalchemy import select

    from app.modules.social.models import Follow

    session = event.payload["session"]
    actor_id = event.payload["actor_id"]

    for badge in event.payload.get("badges", []):
        notification = await service.notify(
            session,
            recipient_id=actor_id,
            actor_id=None,
            type_="badge_earned",
            target_type="badge",
            target_id=badge["key"],
            target_title=badge["label"],
        )
        await _push_once(
            session, notification, title="Badge unlocked", body=f"You earned {badge['label']}."
        )

    post_id = event.payload.get("post_id")
    if not post_id:
        # Nothing was shared, so there is nothing for followers to be told about.
        return

    followers = list(
        (
            await session.execute(
                select(Follow.follower_id)
                .where(Follow.followee_id == actor_id)
                .limit(FOLLOWER_FANOUT_LIMIT)
            )
        ).scalars()
    )
    name = await _first_name(session, actor_id)
    for follower_id in followers:
        notification = await service.notify(
            session,
            recipient_id=follower_id,
            actor_id=actor_id,
            type_="friend_completed",
            target_type="post",
            target_id=post_id,
            target_title=event.payload.get("title"),
        )
        await _push_once(
            session,
            notification,
            title=f"{name} finished {event.payload.get('title') or 'a task'}",
            body="Day made. Yours next?",
        )


@bus.on("climb.logged")
async def _climb_logged(event: Event) -> None:
    session = event.payload["session"]
    name = await _first_name(session, event.payload["actor_id"])
    for recipient_id in event.payload.get("recipients", []):
        notification = await service.notify(
            session,
            recipient_id=recipient_id,
            actor_id=event.payload["actor_id"],
            type_="climb_partner_logged",
            target_type="climb",
            target_id=event.payload["climb_id"],
            target_title=event.payload.get("title"),
        )
        await _push_once(
            session,
            notification,
            title=f"{name} logged a session with you",
            body=event.payload.get("title") or "Check out the climb.",
        )


@bus.on("climb.invited")
async def _climb_invited(event: Event) -> None:
    session = event.payload["session"]
    notification = await service.notify(
        session,
        recipient_id=event.payload["target_id"],
        actor_id=event.payload["actor_id"],
        type_="climb_invite",
        target_type="climb",
        target_id=event.payload["climb_id"],
        target_title=event.payload.get("title"),
    )
    name = await _first_name(session, event.payload["actor_id"])
    await _push_once(
        session,
        notification,
        title=f"{name} invited you to climb",
        body=event.payload.get("title") or "Tap to join.",
    )


def register() -> None:
    """Importing this module registers the handlers; called from main."""
    log.debug("notification subscribers registered")

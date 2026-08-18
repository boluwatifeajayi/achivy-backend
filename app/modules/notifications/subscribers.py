"""Event handlers that turn domain events into notifications.

This is why the event bus exists: completion writes a post, the notification
module reads posts, and notifications are written by completion. Going through
the bus keeps that from being an import cycle, and keeps every module unaware
of who is listening.
"""

import logging

from app.core.events import Event, bus
from app.modules.notifications import service

log = logging.getLogger(__name__)

FOLLOWER_FANOUT_LIMIT = 200


@bus.on("post.reacted")
async def _post_reacted(event: Event) -> None:
    await service.notify(
        event.payload["session"],
        recipient_id=event.payload["author_id"],
        actor_id=event.payload["actor_id"],
        type_="post_reaction",
        target_type="post",
        target_id=event.payload["post_id"],
        target_title=event.payload.get("title"),
    )


@bus.on("post.commented")
async def _post_commented(event: Event) -> None:
    await service.notify(
        event.payload["session"],
        recipient_id=event.payload["author_id"],
        actor_id=event.payload["actor_id"],
        type_="post_comment",
        target_type="post",
        target_id=event.payload["post_id"],
        target_title=event.payload.get("title"),
    )


@bus.on("user.followed")
async def _user_followed(event: Event) -> None:
    await service.notify(
        event.payload["session"],
        recipient_id=event.payload["target_id"],
        actor_id=event.payload["actor_id"],
        type_="new_follower",
        target_type="user",
        target_id=event.payload["actor_id"],
    )


@bus.on("user.nudged")
async def _user_nudged(event: Event) -> None:
    await service.notify(
        event.payload["session"],
        recipient_id=event.payload["target_id"],
        actor_id=event.payload["actor_id"],
        type_="nudge_received",
        target_type="user",
        target_id=event.payload["actor_id"],
    )


@bus.on("task.completed")
async def _task_completed(event: Event) -> None:
    """Fan out to followers, and tell the user about their own badges."""
    from sqlalchemy import select

    from app.modules.social.models import Follow

    session = event.payload["session"]
    actor_id = event.payload["actor_id"]

    for badge in event.payload.get("badges", []):
        await service.notify(
            session,
            recipient_id=actor_id,
            actor_id=None,
            type_="badge_earned",
            target_type="badge",
            target_id=badge["key"],
            target_title=badge["label"],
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
    for follower_id in followers:
        await service.notify(
            session,
            recipient_id=follower_id,
            actor_id=actor_id,
            type_="friend_completed",
            target_type="post",
            target_id=post_id,
            target_title=event.payload.get("title"),
        )


@bus.on("climb.logged")
async def _climb_logged(event: Event) -> None:
    session = event.payload["session"]
    for recipient_id in event.payload.get("recipients", []):
        await service.notify(
            session,
            recipient_id=recipient_id,
            actor_id=event.payload["actor_id"],
            type_="climb_partner_logged",
            target_type="climb",
            target_id=event.payload["climb_id"],
            target_title=event.payload.get("title"),
        )


@bus.on("climb.invited")
async def _climb_invited(event: Event) -> None:
    await service.notify(
        event.payload["session"],
        recipient_id=event.payload["target_id"],
        actor_id=event.payload["actor_id"],
        type_="climb_invite",
        target_type="climb",
        target_id=event.payload["climb_id"],
        target_title=event.payload.get("title"),
    )


def register() -> None:
    """Importing this module registers the handlers; called from main."""
    log.debug("notification subscribers registered")

"""Event handlers that turn domain events into notifications.

This is why the event bus exists: completion writes a post, the notification
module reads posts, and notifications are written by completion. Going through
the bus keeps that from being an import cycle, and keeps every module unaware
of who is listening.
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import Event, bus
from app.modules.notifications import copy as phrasing
from app.modules.notifications import push as push_service
from app.modules.notifications import service
from app.modules.notifications.models import Notification
from app.modules.users.models import User

log = logging.getLogger(__name__)

FOLLOWER_FANOUT_LIMIT = 200


async def _first_name(session: AsyncSession, user_id: str | None) -> str:
    user = await session.get(User, user_id) if user_id else None
    return (user.name.split(" ")[0] if user and user.name else None) or "Someone"


def _as_kwargs(chosen: tuple[str, str]) -> dict[str, str]:
    """pick() returns a (title, body) pair; _push_once takes them by name."""
    title, body = chosen
    return {"title": title, "body": body}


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


@bus.on("message.sent")
async def _message_sent(event: Event) -> None:
    """A message should reach someone who is not looking at the app.

    Chat is the one place where collapsing per day is too quiet: two messages
    eight hours apart are two separate things you want to know about. But
    buzzing per message turns a burst of five into five buzzes.

    The rule is the one a person would expect: if you are caught up, the next
    message buzzes. If you are already sitting on unread messages you have
    been told, so the rest land silently until you read them.
    """
    session = event.payload["session"]
    sender_id = event.payload["sender_id"]
    conversation_id = event.payload["conversation_id"]
    preview = (event.payload.get("preview") or "").strip()

    heading = await _message_heading(session, event, sender_id)

    for recipient in event.payload.get("recipients", []):
        notification = await service.notify(
            session,
            recipient_id=recipient["user_id"],
            actor_id=sender_id,
            type_="message_received",
            target_type="conversation",
            target_id=conversation_id,
            target_title=heading,
        )
        if notification is None or not recipient.get("was_caught_up"):
            continue
        # Deliberately not _push_once: the day-long collapse bucket is what
        # makes the list readable, and it is the wrong gate for chat.
        await push_service.dispatch(
            session, notification, title=heading, body=preview or "Sent you a message"
        )


async def _message_heading(session: AsyncSession, event: Event, sender_id: str) -> str:
    """What the recipient sees at the top: the group's name, or the sender's."""
    if event.payload.get("kind") == "group" and event.payload.get("group_id"):
        from app.modules.groups.models import Group

        group = await session.get(Group, event.payload["group_id"])
        if group is not None:
            return group.name
    sender = await session.get(User, sender_id)
    return sender.name if sender and sender.name else "New message"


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
    title, body = phrasing.pick(
        phrasing.POST_REACTION,
        seed=event.payload["author_id"],
        name=name,
        title=event.payload.get("title") or "Tap to see it.",
    )
    await _push_once(session, notification, title=title, body=body)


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
    title, body = phrasing.pick(
        phrasing.POST_COMMENT,
        seed=event.payload["author_id"],
        name=name,
        title=event.payload.get("title") or "Tap to read it.",
    )
    await _push_once(session, notification, title=title, body=body)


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
    title, body = phrasing.pick(phrasing.NEW_FOLLOWER, seed=event.payload["target_id"], name=name)
    await _push_once(session, notification, title=title, body=body)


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
        session,
        notification,
        **_as_kwargs(
            phrasing.pick(
                phrasing.NUDGE_RECEIVED,
                seed=event.payload["target_id"],
                name=name,
                note=event.payload.get("note") or "They are thinking of you.",
            )
        ),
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
            session,
            notification,
            **_as_kwargs(phrasing.pick(phrasing.BADGE_EARNED, seed=actor_id, label=badge["label"])),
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
        title, body = phrasing.pick(
            phrasing.FRIEND_COMPLETED,
            seed=follower_id,
            # Fetched once above: this loop runs per follower, up to 200.
            name=name,
            title=event.payload.get("title") or "a task",
            streak=event.payload.get("streak") or "",
        )
        await _push_once(session, notification, title=title, body=body)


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
            **_as_kwargs(
                phrasing.pick(
                    phrasing.CLIMB_PARTNER_LOGGED,
                    seed=recipient_id,
                    name=name,
                    title=event.payload.get("title") or "Check out the climb.",
                )
            ),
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
        **_as_kwargs(
            phrasing.pick(
                phrasing.CLIMB_INVITE,
                seed=event.payload["target_id"],
                name=name,
                title=event.payload.get("title") or "Tap to join.",
            )
        ),
    )


def register() -> None:
    """Importing this module registers the handlers; called from main."""
    log.debug("notification subscribers registered")

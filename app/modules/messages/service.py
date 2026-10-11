"""Conversations and messages."""

import logging

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import utcnow
from app.core.errors import Forbidden, NotFound, ValidationFailed
from app.core.events import bus
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.messages.models import Conversation, ConversationParticipant, Message
from app.modules.social.service import blocked_ids, is_blocked_either_way
from app.modules.users.models import User

log = logging.getLogger(__name__)

PREVIEW_LENGTH = 120


def pair_key(a: str, b: str) -> str:
    """Sorted so either direction produces the same key, which is what makes
    opening a thread idempotent."""
    return ":".join(sorted((a, b)))


async def participant_row(
    session: AsyncSession, conversation_id: str, user_id: str
) -> ConversationParticipant | None:
    result = await session.execute(
        select(ConversationParticipant).where(
            ConversationParticipant.conversation_id == conversation_id,
            ConversationParticipant.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def assert_participant(
    session: AsyncSession, conversation_id: str, user: User
) -> tuple[Conversation, ConversationParticipant]:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFound("That conversation no longer exists.")
    row = await participant_row(session, conversation_id, user.id)
    if row is None:
        raise Forbidden("You are not in that conversation.")
    return conversation, row


async def open_direct(session: AsyncSession, viewer: User, other_id: str) -> Conversation:
    """Opens or returns the existing thread. Never creates a duplicate."""
    if other_id == viewer.id:
        raise ValidationFailed("You cannot message yourself.")

    other = await session.get(User, other_id)
    if other is None or not other.is_active:
        raise NotFound("That person no longer exists.")
    if await is_blocked_either_way(session, viewer.id, other_id):
        raise NotFound("That person no longer exists.")

    key = pair_key(viewer.id, other_id)
    existing = await session.execute(select(Conversation).where(Conversation.pair_key == key))
    conversation = existing.scalar_one_or_none()
    if conversation is not None:
        return conversation

    conversation = Conversation(kind="direct", pair_key=key)
    session.add(conversation)
    try:
        await session.flush()
    except IntegrityError:
        # Two taps at once: the unique key settles it, so re-read the winner.
        await session.rollback()
        existing = await session.execute(select(Conversation).where(Conversation.pair_key == key))
        return existing.scalar_one()

    for user_id in (viewer.id, other_id):
        session.add(ConversationParticipant(conversation_id=conversation.id, user_id=user_id))
    await session.flush()
    return conversation


async def open_group(session: AsyncSession, viewer: User, group_id: str) -> Conversation:
    """Opens (or returns) a group's shared thread. The viewer must already be
    a member of the group. Membership isn't eagerly synced onto the
    conversation — a member gets added as a participant the first time *they*
    open it, whether that's before or after the conversation itself first
    got created by someone else. Leaving the group does not remove a
    participant from the thread, so chat history survives a re-join.
    """
    from app.modules.groups.service import get_group, is_member

    if not await is_member(session, group_id, viewer.id):
        raise Forbidden("Join the group to chat with it.")

    existing = await session.execute(select(Conversation).where(Conversation.group_id == group_id))
    conversation = existing.scalar_one_or_none()

    if conversation is None:
        group = await get_group(session, group_id)
        conversation = Conversation(
            kind="group", group_id=group_id, title=group.name, icon_key=group.icon_key
        )
        session.add(conversation)
        try:
            await session.flush()
        except IntegrityError:
            # Two members opening the chat for the first time at once.
            await session.rollback()
            existing = await session.execute(
                select(Conversation).where(Conversation.group_id == group_id)
            )
            conversation = existing.scalar_one()

    if await participant_row(session, conversation.id, viewer.id) is None:
        session.add(ConversationParticipant(conversation_id=conversation.id, user_id=viewer.id))
        await session.flush()

    return conversation


async def participants_of(session: AsyncSession, conversation_id: str) -> list[User]:
    result = await session.execute(
        select(User)
        .join(ConversationParticipant, ConversationParticipant.user_id == User.id)
        .where(ConversationParticipant.conversation_id == conversation_id)
    )
    return list(result.scalars())


async def title_for(session: AsyncSession, conversation: Conversation, viewer: User) -> str:
    if conversation.title:
        return conversation.title
    others = [u for u in await participants_of(session, conversation.id) if u.id != viewer.id]
    return others[0].name if others else "Conversation"


async def inbox(session: AsyncSession, viewer: User) -> list[tuple[Conversation, int]]:
    """Most recent first. Reads the denormalised counter, never counts rows."""
    hidden_pairs = []
    rows = (
        await session.execute(
            select(Conversation, ConversationParticipant.unread_count)
            .join(
                ConversationParticipant,
                ConversationParticipant.conversation_id == Conversation.id,
            )
            .where(ConversationParticipant.user_id == viewer.id)
            .order_by(
                Conversation.last_message_at.desc().nulls_last(),
                Conversation.created_at.desc(),
                Conversation.id.desc(),
            )
        )
    ).all()

    result = []
    for conversation, unread in rows:
        if conversation.kind == "direct" and conversation.pair_key:
            a, b = conversation.pair_key.split(":")
            other = b if a == viewer.id else a
            if await is_blocked_either_way(session, viewer.id, other):
                hidden_pairs.append(conversation.id)
                continue
        result.append((conversation, unread))
    return result


async def send(
    session: AsyncSession,
    viewer: User,
    conversation_id: str,
    *,
    type_: str,
    text: str | None,
    post_id: str | None,
    client_id: str | None,
) -> Message:
    conversation, sender_row = await assert_participant(session, conversation_id, viewer)

    if conversation.kind == "direct" and conversation.pair_key:
        a, b = conversation.pair_key.split(":")
        other = b if a == viewer.id else a
        if await is_blocked_either_way(session, viewer.id, other):
            raise NotFound("That conversation no longer exists.")

    if client_id:
        # A retry after a dropped response must not post twice.
        existing = await session.execute(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.sender_id == viewer.id,
                Message.client_id == client_id,
            )
        )
        already = existing.scalar_one_or_none()
        if already is not None:
            return already

    if type_ == "proof":
        from app.modules.feed.models import Post

        post = await session.get(Post, post_id)
        if post is None or post.deleted_at is not None:
            raise ValidationFailed("That post no longer exists.", field="postId")

    now = utcnow()
    message = Message(
        conversation_id=conversation_id,
        sender_id=viewer.id,
        sent_at=now,
        type=type_,
        text=text.strip() if text else None,
        post_id=post_id,
        client_id=client_id,
    )
    session.add(message)

    preview = (text or "").strip()[:PREVIEW_LENGTH] if type_ == "text" else "Shared a completion"
    conversation.last_message_preview = preview
    conversation.last_message_sender_id = viewer.id
    conversation.last_message_at = now

    others = list(
        (
            await session.execute(
                select(ConversationParticipant).where(
                    ConversationParticipant.conversation_id == conversation_id,
                    ConversationParticipant.user_id != viewer.id,
                )
            )
        ).scalars()
    )
    # Captured before the increment: whether someone was already sitting on
    # unread messages decides whether this one is worth a buzz.
    recipients = [
        {"user_id": row.user_id, "was_caught_up": row.unread_count == 0} for row in others
    ]
    for row in others:
        row.unread_count += 1

    # Replying means you've seen everything before it. Without this a thread
    # you'd left unread keeps its counter — and its dot — after you answer.
    sender_row.unread_count = 0
    sender_row.last_read_at = now

    await session.flush()

    await bus.emit(
        "message.sent",
        session=session,
        conversation_id=conversation_id,
        message_id=message.id,
        sender_id=viewer.id,
        recipients=recipients,
        kind=conversation.kind,
        group_id=conversation.group_id,
        preview=preview,
    )
    return message


async def history(
    session: AsyncSession, viewer: User, conversation_id: str, cursor: str | None, limit: int
) -> dict:
    """Reverse-chronological and keyset-paginated; the client reverses for
    display. Returns the conversation too, so a deep link is one request."""
    conversation, _ = await assert_participant(session, conversation_id, viewer)

    conditions = [Message.conversation_id == conversation_id]
    # A direct thread with a blocked person is already gone; in a group they're
    # still a member, so their messages are filtered out for the blocker (and
    # for the person they blocked, since a block is invisible both ways).
    if conversation.kind == "group":
        hidden = await blocked_ids(session, viewer.id)
        if hidden:
            conditions.append(Message.sender_id.not_in(hidden))
    after = decode_cursor(cursor)
    if after is not None:
        sent_at, message_id = after
        conditions.append(
            or_(
                Message.sent_at < sent_at,
                and_(Message.sent_at == sent_at, Message.id < message_id),
            )
        )

    rows = list(
        (
            await session.execute(
                select(Message)
                .where(*conditions)
                .order_by(Message.sent_at.desc(), Message.id.desc())
                .limit(limit + 1)
            )
        ).scalars()
    )

    has_more = len(rows) > limit
    rows = rows[:limit]

    proofs = {}
    post_ids = [m.post_id for m in rows if m.post_id]
    if post_ids:
        from app.modules.feed.models import Post
        from app.modules.tasks.models import Task

        posts = (await session.execute(select(Post).where(Post.id.in_(post_ids)))).scalars()
        for post in posts:
            task = await session.get(Task, post.task_id) if post.task_id else None
            proofs[post.id] = {
                "post_id": post.id,
                "title": task.title if task else (post.caption or "A completion"),
                "completed_at": task.completed_at if task else post.created_at,
                "xp": post.xp,
                "photo_url": post.photo_url,
                "photo_blurhash": post.photo_blurhash,
            }

    return {
        "conversation": conversation,
        "messages": rows,
        "proofs": proofs,
        "next_cursor": (
            encode_cursor(rows[-1].sent_at, rows[-1].id) if has_more and rows else None
        ),
    }


async def mark_read(
    session: AsyncSession, viewer: User, conversation_id: str, up_to_message_id: str | None
) -> None:
    _, row = await assert_participant(session, conversation_id, viewer)
    now = utcnow()

    # Reading "up to" a message must not swallow ones that arrived after it —
    # a client that marks the newest message it had loaded, while another
    # landed in flight, would otherwise lose that unread. No (or an unknown)
    # message id means everything.
    anchor = await session.get(Message, up_to_message_id) if up_to_message_id else None
    if anchor is not None and anchor.conversation_id == conversation_id:
        later = await session.scalar(
            select(func.count())
            .select_from(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.sender_id != viewer.id,
                or_(
                    Message.sent_at > anchor.sent_at,
                    and_(Message.sent_at == anchor.sent_at, Message.id > anchor.id),
                ),
            )
        )
        row.unread_count = min(row.unread_count, later or 0)
    else:
        row.unread_count = 0
    row.last_read_at = now
    await session.flush()

"""The feed, likes, reactions and comments."""

import logging

from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, NotFound, ValidationFailed
from app.core.events import bus
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.climbs.models import Climb
from app.modules.feed.models import Comment, Post, PostLike, PostReaction, PostReport
from app.modules.social.service import blocked_ids, following_ids
from app.modules.users.models import User

log = logging.getLogger(__name__)

REACTION_KEYS = ("flame", "thumbs_up", "sparkles")
PAGE_SIZE = 20
TOP_COMMENT_PREVIEW = 1


async def visible_post(session: AsyncSession, viewer: User, post_id: str) -> Post:
    post = await session.get(Post, post_id)
    if post is None or post.deleted_at is not None:
        raise NotFound("That post no longer exists.")
    if post.author_id in await blocked_ids(session, viewer.id):
        raise NotFound("That post no longer exists.")
    return post


async def feed(
    session: AsyncSession, viewer: User, scope: str, cursor: str | None, limit: int
) -> dict:
    """Newest first, keyset-paginated.

    The cursor is (created_at, id), not an offset. With an offset, posts
    inserted while someone scrolls push the page boundary down and they see the
    same row twice.
    """
    hidden = await blocked_ids(session, viewer.id)

    if scope == "friends":
        authors = await following_ids(session, viewer.id)
        authors.append(viewer.id)
        author_filter = Post.author_id.in_(authors)
    elif scope == "groups":
        from app.modules.groups.service import member_ids, my_group_ids

        authors = []
        for group_id in await my_group_ids(session, viewer.id):
            authors.extend(await member_ids(session, group_id))
        if not authors:
            return {"data": [], "next_cursor": None}
        author_filter = Post.author_id.in_(set(authors))
    else:
        # "Everyone" is a public feed of all completions, not an opt-in
        # audience flag — nothing in the client ever sets Post.audience, so
        # gating on it here left this scope permanently empty.
        author_filter = true()

    conditions = [Post.deleted_at.is_(None), Post.in_feed.is_(True), author_filter]
    if hidden:
        conditions.append(Post.author_id.not_in(hidden))

    after = decode_cursor(cursor)
    if after is not None:
        created_at, post_id = after
        conditions.append(
            or_(
                Post.created_at < created_at,
                and_(Post.created_at == created_at, Post.id < post_id),
            )
        )

    result = await session.execute(
        select(Post, User)
        .join(User, User.id == Post.author_id)
        .where(*conditions)
        .order_by(Post.created_at.desc(), Post.id.desc())
        .limit(limit + 1)
    )
    rows = result.all()

    has_more = len(rows) > limit
    rows = rows[:limit]

    posts = [p for p, _ in rows]
    decorations = await decorate(session, viewer, posts)

    data = [
        {"type": "post", "post": {"post": post, "author": author, **decorations[post.id]}}
        for post, author in rows
    ]
    next_cursor = (
        encode_cursor(rows[-1][0].created_at, rows[-1][0].id) if has_more and rows else None
    )
    return {"data": data, "next_cursor": next_cursor}


async def decorate(session: AsyncSession, viewer: User, posts: list[Post]) -> dict:
    """Viewer state and reaction counts for a page of posts, in three queries
    rather than three per post."""
    if not posts:
        return {}
    ids = [p.id for p in posts]

    liked = set(
        (
            await session.execute(
                select(PostLike.post_id).where(
                    PostLike.post_id.in_(ids), PostLike.user_id == viewer.id
                )
            )
        ).scalars()
    )

    counts = (
        await session.execute(
            select(PostReaction.post_id, PostReaction.key, func.count())
            .where(PostReaction.post_id.in_(ids))
            .group_by(PostReaction.post_id, PostReaction.key)
        )
    ).all()

    mine = set(
        (
            await session.execute(
                select(PostReaction.post_id, PostReaction.key).where(
                    PostReaction.post_id.in_(ids), PostReaction.user_id == viewer.id
                )
            )
        ).all()
    )

    climbs = {}
    climb_ids = [p.climb_id for p in posts if p.climb_id]
    if climb_ids:
        rows = await session.execute(select(Climb).where(Climb.id.in_(climb_ids)))
        climbs = {c.id: {"id": c.id, "title": c.title} for c in rows.scalars()}

    by_post: dict[str, dict] = {}
    for post in posts:
        reactions = []
        for key in REACTION_KEYS:
            count = next((c for pid, k, c in counts if pid == post.id and k == key), 0)
            if count or (post.id, key) in mine:
                reactions.append({"key": key, "count": count, "reacted": (post.id, key) in mine})
        by_post[post.id] = {
            "liked": post.id in liked,
            "reactions": reactions,
            "climb": climbs.get(post.climb_id),
            "top_comment": None,
        }
    return by_post


async def top_comment(session: AsyncSession, post_id: str) -> tuple[Comment, User] | None:
    row = await session.execute(
        select(Comment, User)
        .join(User, User.id == Comment.author_id)
        .where(
            Comment.post_id == post_id,
            Comment.parent_id.is_(None),
            Comment.deleted_at.is_(None),
        )
        .order_by(Comment.created_at)
        .limit(TOP_COMMENT_PREVIEW)
    )
    return row.first()


async def set_like(session: AsyncSession, viewer: User, post_id: str, liked: bool) -> dict:
    post = await visible_post(session, viewer, post_id)

    existing = await session.execute(
        select(PostLike).where(PostLike.post_id == post_id, PostLike.user_id == viewer.id)
    )
    row = existing.scalar_one_or_none()

    if liked and row is None:
        try:
            session.add(PostLike(post_id=post_id, user_id=viewer.id))
            await session.flush()
            post.like_count += 1
            await bus.emit(
                "post.reacted",
                session=session,
                author_id=post.author_id,
                actor_id=viewer.id,
                post_id=post.id,
                title=post.caption,
            )
        except IntegrityError:
            await session.rollback()  # liking twice is idempotent by nature
    elif not liked and row is not None:
        await session.delete(row)
        post.like_count = max(0, post.like_count - 1)
        await session.flush()

    return {"liked": liked, "like_count": post.like_count}


async def set_reaction(
    session: AsyncSession, viewer: User, post_id: str, key: str, on: bool
) -> list[dict]:
    post = await visible_post(session, viewer, post_id)

    existing = await session.execute(
        select(PostReaction).where(
            PostReaction.post_id == post_id,
            PostReaction.user_id == viewer.id,
            PostReaction.key == key,
        )
    )
    row = existing.scalar_one_or_none()

    if on and row is None:
        session.add(PostReaction(post_id=post_id, user_id=viewer.id, key=key))
        await bus.emit(
            "post.reacted",
            session=session,
            author_id=post.author_id,
            actor_id=viewer.id,
            post_id=post.id,
            title=post.caption,
        )
    elif not on and row is not None:
        await session.delete(row)
    await session.flush()

    # Return the whole array so counts stay consistent on the client.
    return (await decorate(session, viewer, [post]))[post.id]["reactions"]


async def add_comment(
    session: AsyncSession, viewer: User, post_id: str, body: str, parent_id: str | None
) -> Comment:
    post = await visible_post(session, viewer, post_id)

    parent = None
    if parent_id:
        parent = await session.get(Comment, parent_id)
        if parent is None or parent.post_id != post_id:
            raise ValidationFailed("That comment no longer exists.", field="parentId")
        # One nesting level: replying to a reply attaches to its parent.
        if parent.parent_id is not None:
            parent = await session.get(Comment, parent.parent_id)

    comment = Comment(
        post_id=post_id,
        author_id=viewer.id,
        parent_id=parent.id if parent else None,
        body=body.strip(),
    )
    session.add(comment)
    if parent is not None:
        parent.reply_count += 1
    else:
        post.comment_count += 1
    await session.flush()

    await bus.emit(
        "post.commented",
        session=session,
        author_id=parent.author_id if parent is not None else post.author_id,
        actor_id=viewer.id,
        post_id=post.id,
        title=post.caption,
    )
    return comment


async def list_comments(
    session: AsyncSession, viewer: User, post_id: str, cursor: str | None, limit: int
) -> dict:
    await visible_post(session, viewer, post_id)

    # Comments from anyone blocked (either way) are hidden, replies included.
    hidden = await blocked_ids(session, viewer.id)
    conditions = [
        Comment.post_id == post_id,
        Comment.parent_id.is_(None),
        Comment.deleted_at.is_(None),
    ]
    if hidden:
        conditions.append(Comment.author_id.not_in(hidden))
    after = decode_cursor(cursor)
    if after is not None:
        created_at, comment_id = after
        conditions.append(
            or_(
                Comment.created_at > created_at,
                and_(Comment.created_at == created_at, Comment.id > comment_id),
            )
        )

    rows = (
        await session.execute(
            select(Comment, User)
            .join(User, User.id == Comment.author_id)
            .where(*conditions)
            .order_by(Comment.created_at, Comment.id)
            .limit(limit + 1)
        )
    ).all()

    has_more = len(rows) > limit
    rows = rows[:limit]

    replies_by_parent: dict[str, list] = {}
    if rows:
        reply_rows = (
            await session.execute(
                select(Comment, User)
                .join(User, User.id == Comment.author_id)
                .where(
                    Comment.parent_id.in_([c.id for c, _ in rows]),
                    Comment.deleted_at.is_(None),
                    *([Comment.author_id.not_in(hidden)] if hidden else []),
                )
                .order_by(Comment.created_at)
            )
        ).all()
        for reply, author in reply_rows:
            replies_by_parent.setdefault(reply.parent_id, []).append((reply, author))

    return {
        "rows": rows,
        "replies": replies_by_parent,
        "next_cursor": (
            encode_cursor(rows[-1][0].created_at, rows[-1][0].id) if has_more and rows else None
        ),
    }


async def delete_comment(session: AsyncSession, viewer: User, comment_id: str) -> None:
    comment = await session.get(Comment, comment_id)
    if comment is None or comment.deleted_at is not None:
        raise NotFound("That comment no longer exists.")

    post = await session.get(Post, comment.post_id)
    # The author of the comment, or the owner of the post it sits under.
    if comment.author_id != viewer.id and (post is None or post.author_id != viewer.id):
        raise Forbidden("That is not your comment.")

    from app.core.database import utcnow

    comment.deleted_at = utcnow()
    if comment.parent_id:
        parent = await session.get(Comment, comment.parent_id)
        if parent is not None:
            parent.reply_count = max(0, parent.reply_count - 1)
    elif post is not None:
        post.comment_count = max(0, post.comment_count - 1)
    await session.flush()


async def delete_post(session: AsyncSession, viewer: User, post_id: str) -> None:
    post = await session.get(Post, post_id)
    if post is None or post.deleted_at is not None:
        raise NotFound("That post no longer exists.")
    if post.author_id != viewer.id:
        raise Forbidden("That is not your post.")

    from app.core.database import utcnow

    # Unsharing is not undoing: the task completion, XP and streak all stand.
    post.deleted_at = utcnow()
    await session.flush()


async def report_post(session: AsyncSession, viewer: User, post_id: str, reason: str) -> None:
    await visible_post(session, viewer, post_id)
    session.add(PostReport(post_id=post_id, reporter_id=viewer.id, reason=reason.strip()))
    await session.flush()


async def feed_for_authors(
    session: AsyncSession,
    viewer: User,
    authors: list[str],
    cursor: str | None,
    limit: int,
    *,
    photos_only: bool = False,
    include_unshared: bool = False,
) -> dict:
    """Same keyset query as the main feed, scoped to a fixed set of authors.

    `photos_only` filters in SQL rather than leaving it to the caller. A proof
    grid that fetched mixed pages and dropped the text-only rows would return
    short pages — sometimes empty ones, with `nextCursor` still set — and an
    infinite scroll cannot tell that apart from the end of the list.

    `include_unshared` is for one person's own profile timeline: a proof photo
    from a task that wasn't shared to the feed still belongs on their Proof grid.
    Every other caller (a group's feed) leaves it off.

    Posts past PROOF_RETENTION_DAYS have had `photo_url` nulled by the
    retention job, so they fall out of this filter on their own and the grid
    ends where the surviving photos do.
    """
    if not authors:
        return {"data": [], "next_cursor": None}

    hidden = await blocked_ids(session, viewer.id)
    conditions = [Post.deleted_at.is_(None), Post.author_id.in_(set(authors))]
    if not include_unshared:
        conditions.append(Post.in_feed.is_(True))
    if photos_only:
        conditions.append(Post.photo_url.is_not(None))
    if hidden:
        conditions.append(Post.author_id.not_in(hidden))

    after = decode_cursor(cursor)
    if after is not None:
        created_at, post_id = after
        conditions.append(
            or_(
                Post.created_at < created_at,
                and_(Post.created_at == created_at, Post.id < post_id),
            )
        )

    rows = (
        await session.execute(
            select(Post, User)
            .join(User, User.id == Post.author_id)
            .where(*conditions)
            .order_by(Post.created_at.desc(), Post.id.desc())
            .limit(limit + 1)
        )
    ).all()

    has_more = len(rows) > limit
    rows = rows[:limit]
    decorations = await decorate(session, viewer, [p for p, _ in rows])

    return {
        "data": [{"post": post, "author": author, **decorations[post.id]} for post, author in rows],
        "next_cursor": (
            encode_cursor(rows[-1][0].created_at, rows[-1][0].id) if has_more and rows else None
        ),
    }

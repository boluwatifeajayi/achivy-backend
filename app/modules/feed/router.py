from typing import Literal

from fastapi import APIRouter, Query, Response, status

from app.core.deps import CurrentUser, DbSession
from app.modules.feed import service
from app.modules.feed.schemas import (
    ClimbRefOut,
    CommentIn,
    CommentOut,
    CommentPage,
    FeedPage,
    FeedPostItem,
    LikeOut,
    PostOut,
    ReactionIn,
    ReactionSummaryOut,
    ReportIn,
)
from app.modules.users.schemas import UserOut

router = APIRouter(tags=["feed"])


def _comment_out(comment, author, viewer, replies=()) -> CommentOut:
    return CommentOut(
        id=comment.id,
        author=UserOut.from_user(author, viewer=viewer),
        body=comment.body,
        created_at=comment.created_at,
        reply_count=comment.reply_count,
        replies=[_comment_out(r, a, viewer) for r, a in replies],
    )


def _post_out(post, author, viewer, extra: dict, top=None) -> PostOut:
    return PostOut(
        id=post.id,
        author=UserOut.from_user(author, viewer=viewer),
        created_at=post.created_at,
        caption=post.caption,
        category=post.category,
        photo_url=post.photo_url,
        photo_blurhash=post.photo_blurhash,
        author_streak=post.author_streak,
        xp=post.xp,
        climb=ClimbRefOut(**extra["climb"]) if extra.get("climb") else None,
        like_count=post.like_count,
        liked=extra["liked"],
        comment_count=post.comment_count,
        top_comment=top,
        reactions=[ReactionSummaryOut(**r) for r in extra["reactions"]],
    )


@router.get("/feed", response_model=FeedPage)
async def get_feed(
    user: CurrentUser,
    session: DbSession,
    scope: Literal["friends", "groups", "everyone"] = Query("friends"),
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=50),
) -> FeedPage:
    """Newest first, keyset cursor so inserts mid-scroll cannot duplicate rows."""
    page = await service.feed(session, user, scope, cursor, limit)
    return FeedPage(
        data=[
            FeedPostItem(
                post=_post_out(item["post"]["post"], item["post"]["author"], user, item["post"])
            )
            for item in page["data"]
        ],
        next_cursor=page["next_cursor"],
    )


@router.get("/posts/{post_id}", response_model=PostOut)
async def get_post(post_id: str, user: CurrentUser, session: DbSession) -> PostOut:
    post = await service.visible_post(session, user, post_id)
    author = await session.get(type(user), post.author_id)
    extra = (await service.decorate(session, user, [post]))[post.id]

    top = await service.top_comment(session, post.id)
    top_out = _comment_out(top[0], top[1], user) if top else None
    return _post_out(post, author, user, extra, top_out)


@router.post("/posts/{post_id}/like", response_model=LikeOut)
async def like_post(post_id: str, user: CurrentUser, session: DbSession) -> LikeOut:
    return LikeOut(**await service.set_like(session, user, post_id, True))


@router.delete("/posts/{post_id}/like", response_model=LikeOut)
async def unlike_post(post_id: str, user: CurrentUser, session: DbSession) -> LikeOut:
    return LikeOut(**await service.set_like(session, user, post_id, False))


@router.post("/posts/{post_id}/reactions", response_model=list[ReactionSummaryOut])
async def add_reaction(
    post_id: str, payload: ReactionIn, user: CurrentUser, session: DbSession
) -> list[ReactionSummaryOut]:
    reactions = await service.set_reaction(session, user, post_id, payload.key, True)
    return [ReactionSummaryOut(**r) for r in reactions]


@router.delete("/posts/{post_id}/reactions/{key}", response_model=list[ReactionSummaryOut])
async def remove_reaction(
    post_id: str, key: str, user: CurrentUser, session: DbSession
) -> list[ReactionSummaryOut]:
    reactions = await service.set_reaction(session, user, post_id, key, False)
    return [ReactionSummaryOut(**r) for r in reactions]


@router.post(
    "/posts/{post_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED
)
async def add_comment(
    post_id: str, payload: CommentIn, user: CurrentUser, session: DbSession
) -> CommentOut:
    comment = await service.add_comment(session, user, post_id, payload.body, payload.parent_id)
    return _comment_out(comment, user, user)


@router.get("/posts/{post_id}/comments", response_model=CommentPage)
async def list_comments(
    post_id: str,
    user: CurrentUser,
    session: DbSession,
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=50),
) -> CommentPage:
    page = await service.list_comments(session, user, post_id, cursor, limit)
    return CommentPage(
        data=[
            _comment_out(comment, author, user, page["replies"].get(comment.id, []))
            for comment, author in page["rows"]
        ],
        next_cursor=page["next_cursor"],
    )


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(comment_id: str, user: CurrentUser, session: DbSession) -> Response:
    await service.delete_comment(session, user, comment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(post_id: str, user: CurrentUser, session: DbSession) -> Response:
    """Removes the post, leaves the completion, XP and streak intact."""
    await service.delete_post(session, user, post_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/posts/{post_id}/report", status_code=status.HTTP_204_NO_CONTENT)
async def report_post(
    post_id: str, payload: ReportIn, user: CurrentUser, session: DbSession
) -> Response:
    await service.report_post(session, user, post_id, payload.reason)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

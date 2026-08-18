import datetime as dt
from typing import Literal

from pydantic import Field

from app.core.schemas import Schema
from app.modules.users.schemas import UserOut

ReactionKey = Literal["flame", "thumbs_up", "sparkles"]


class ReactionSummaryOut(Schema):
    """Never defined as an entity in the contract, though Post references it."""

    key: ReactionKey
    count: int
    reacted: bool


class CommentOut(Schema):
    id: str
    author: UserOut
    body: str
    created_at: dt.datetime
    reply_count: int = 0
    replies: list["CommentOut"] = []


class ClimbRefOut(Schema):
    id: str
    title: str


class PostOut(Schema):
    id: str
    # Embedded, not an id: the feed must not N+1.
    author: UserOut
    created_at: dt.datetime
    caption: str | None = None
    category: str
    photo_url: str | None = None
    photo_blurhash: str | None = None
    author_streak: int
    xp: int
    climb: ClimbRefOut | None = None
    like_count: int
    liked: bool
    comment_count: int
    top_comment: CommentOut | None = None
    reactions: list[ReactionSummaryOut] = []


class FeedPostItem(Schema):
    type: Literal["post"] = "post"
    post: PostOut


class FeedCompletionItem(Schema):
    type: Literal["completion"] = "completion"
    user: UserOut
    task_title: str
    completed_at: dt.datetime


class FeedPage(Schema):
    data: list[FeedPostItem | FeedCompletionItem]
    next_cursor: str | None = None


class LikeOut(Schema):
    liked: bool
    like_count: int


class ReactionIn(Schema):
    key: ReactionKey


class CommentIn(Schema):
    body: str = Field(min_length=1, max_length=500)
    parent_id: str | None = None


class ReportIn(Schema):
    reason: str = Field(min_length=1, max_length=120)


class CommentPage(Schema):
    data: list[CommentOut]
    next_cursor: str | None = None

import datetime as dt
from typing import Literal

from app.core.schemas import Schema
from app.modules.users.schemas import UserOut

NotificationType = Literal[
    "friend_completed",
    "badge_earned",
    "post_comment",
    "post_reaction",
    "new_follower",
    "nudge_received",
    "group_goal_met",
    "streak_at_risk",
    "climb_partner_logged",
    # Not in the contract's closed enum, though it sends this notification.
    # Contract gap: the client cannot render a type it does not know.
    "climb_invite",
]

TargetType = Literal["post", "user", "group", "climb", "badge", "streak"]


class TargetOut(Schema):
    type: TargetType
    id: str
    title: str | None = None


class NotificationOut(Schema):
    id: str
    type: NotificationType
    # [Theo] -> "Theo finished..."; three -> "Theo and 2 others". The client
    # writes the sentence; we supply the people.
    actors: list[UserOut] = []
    actor_count: int = 0
    target: TargetOut
    created_at: dt.datetime
    read_at: dt.datetime | None = None


class NotificationPage(Schema):
    data: list[NotificationOut]
    unread_count: int
    next_cursor: str | None = None


class MarkReadIn(Schema):
    ids: list[str] = []
    all: bool = False


class UnreadOut(Schema):
    unread_count: int

import datetime as dt
from typing import Literal

from app.core.schemas import Schema
from app.modules.users.schemas import UserOut


class WeeklyGoalOut(Schema):
    done: int
    target: int
    label: str


class LeaderboardEntryOut(Schema):
    rank: int
    user: UserOut
    xp: int


class GroupOut(Schema):
    id: str
    name: str
    description: str | None = None
    # A string from a fixed vocabulary the client maps to a glyph, never a
    # component and never a rendered icon.
    icon_key: str
    member_count: int
    joined: bool
    weekly_goal: WeeklyGoalOut | None = None
    members: list[UserOut] = []
    leaderboard: list[LeaderboardEntryOut] = []


class MembershipOut(Schema):
    joined: bool
    # Authoritative: the client currently increments its own copy and drifts.
    member_count: int


class GroupFilter(Schema):
    filter: Literal["mine", "discover"] = "mine"


class MemberPage(Schema):
    data: list[UserOut]
    next_cursor: str | None = None
    joined_at: dt.datetime | None = None

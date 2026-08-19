import datetime as dt
from typing import Literal

from pydantic import Field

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
    # New field, not yet in API-CONTRACT.md — see TASKS.md Phase 8: user-created
    # groups. False for the editorial seed groups, which have no owner.
    is_owner: bool = False
    weekly_goal: WeeklyGoalOut | None = None
    members: list[UserOut] = []
    leaderboard: list[LeaderboardEntryOut] = []


class MembershipOut(Schema):
    joined: bool
    # Authoritative: the client currently increments its own copy and drifts.
    member_count: int


class GroupFilter(Schema):
    filter: Literal["mine", "discover"] = "mine"


class CreateGroupIn(Schema):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=280)
    icon_key: str = "circle"


class MemberPage(Schema):
    data: list[UserOut]
    next_cursor: str | None = None
    joined_at: dt.datetime | None = None

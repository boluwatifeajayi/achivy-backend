import datetime as dt
from typing import Literal

from pydantic import Field

from app.core.schemas import Schema
from app.modules.tasks.enums import CategoryKey
from app.modules.users.schemas import UserOut

Measure = Literal["count", "milestones", "streak"]
Visibility = Literal["friends", "partner", "private", "group"]


class MilestoneOut(Schema):
    id: str
    label: str
    done: bool
    next: bool = False


class RecentLogOut(Schema):
    user_id: str
    name: str
    note: str | None = None
    logged_at: dt.datetime


class SharedClimbOut(Schema):
    partner: UserOut
    mine: int
    theirs: int
    status: str
    recent: list[RecentLogOut] = []


class GroupContributorOut(Schema):
    user: UserOut
    contribution: int


class GroupClimbOut(Schema):
    """The N-person equivalent of `shared` — one bar, every current group
    member's own total against it. New, not yet in API-CONTRACT.md — see
    achivy-backend TASKS.md Phase 5/8."""

    group_id: str
    group_name: str
    contributors: list[GroupContributorOut] = []
    recent: list[RecentLogOut] = []


class ClimbOut(Schema):
    id: str
    title: str
    description: str | None = None
    category: CategoryKey
    measure: Measure
    current: int
    target: int
    unit: str
    visibility: Visibility
    finish_by: dt.date | None = None
    # Server-computed. The client only renders these.
    weeks_left: int | None = None
    on_pace: Literal["ahead", "on pace", "behind"] | None = None
    shared: SharedClimbOut | None = None
    group: GroupClimbOut | None = None
    milestones: list[MilestoneOut] = []
    watchers: list[UserOut] = []
    author: UserOut | None = None


class MilestoneIn(Schema):
    label: str = Field(min_length=1, max_length=120)
    at_value: int = Field(ge=0)


class CreateClimbIn(Schema):
    title: str = Field(min_length=1, max_length=120)
    description: str | None = None
    category: CategoryKey = CategoryKey.none
    measure: Measure = "count"
    target: int = Field(gt=0)
    unit: str = Field(default="sessions", max_length=30)
    visibility: Visibility = "friends"
    partner_user_id: str | None = None
    group_id: str | None = None
    finish_by: dt.date | None = None
    milestones: list[MilestoneIn] = []


class UpdateClimbIn(Schema):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    target: int | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=30)
    visibility: Visibility | None = None
    finish_by: dt.date | None = None


class LogSessionIn(Schema):
    amount: int = Field(default=1, gt=0)
    note: str | None = Field(default=None, max_length=280)
    media_id: str | None = None
    logged_at: dt.datetime | None = None


class WatchersIn(Schema):
    user_ids: list[str]


class ClimbSessionOut(Schema):
    climb: ClimbOut
    milestone_reached: MilestoneOut | None = None

import datetime as dt
from typing import Literal

from pydantic import Field

from app.core.schemas import Schema
from app.modules.tasks.enums import CategoryKey
from app.modules.users.schemas import UserOut


class TaskOut(Schema):
    id: str
    title: str
    category: CategoryKey
    xp: int
    # dueAt null with allDay true is the "Anytime" case. Two facts, two fields:
    # the client formats the display string, never the server.
    due_at: dt.datetime | None = None
    all_day: bool
    completed: bool
    completed_at: dt.datetime | None = None
    requires_proof: bool
    share_to_feed: bool
    climb_id: str | None = None
    shared_with: UserOut | None = None
    # The local day this task is scheduled on — always set (an "Anytime" task
    # still belongs to one specific day). New: lets the client group tasks
    # into past/today/upcoming instead of only ever fetching one day at a
    # time. Not yet in API-CONTRACT.md's Task entity — see TASKS.md.
    scheduled_on: dt.date


class TodaySummary(Schema):
    total: int
    completed: int
    xp_earned: int
    combo_multiplier: int
    combo_expires_at: dt.datetime | None = None


class TodayOut(Schema):
    date: dt.date
    tasks: list[TaskOut]
    summary: TodaySummary


class AgendaOut(Schema):
    """Everything pending outside of today — the Past and Later tabs.

    New endpoint, unverified — see TASKS.md Phase 3.
    """

    overdue: list[TaskOut]
    upcoming: list[TaskOut]


class CreateTaskIn(Schema):
    title: str = Field(min_length=1, max_length=120)
    category: CategoryKey = CategoryKey.none
    due_at: dt.datetime | None = None
    all_day: bool = True
    requires_proof: bool = False
    share_to_feed: bool = True
    climb_id: str | None = None
    # Not in the contract's POST body. Without it there is no way to create an
    # "Anytime" task for a day other than today, because dueAt is null in
    # exactly that case. Defaults to the user's today. Contract gap.
    date: dt.date | None = None


class UpdateTaskIn(Schema):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    category: CategoryKey | None = None
    due_at: dt.datetime | None = None
    all_day: bool | None = None
    requires_proof: bool | None = None
    share_to_feed: bool | None = None
    climb_id: str | None = None
    date: dt.date | None = None


# --------------------------------------------------------------------------
# Completion
# --------------------------------------------------------------------------


class CompleteTaskIn(Schema):
    completed_at: dt.datetime | None = None
    media_id: str | None = None
    caption: str | None = Field(default=None, max_length=280)
    audience: Literal["friends", "group", "everyone"] = "friends"


class AwardsOut(Schema):
    xp_earned: int
    combo_multiplier: int
    coins_earned: int
    # New balances, not deltas: the client displays what it is given and never
    # computes a balance of its own.
    xp_total: int
    coin_balance: int
    level: int
    leveled_up: bool


class StreakOut(Schema):
    current: int
    best: int
    extended_today: bool


class BadgeOut(Schema):
    key: str
    label: str
    earned_at: dt.datetime


class PostSummaryOut(Schema):
    id: str
    created_at: dt.datetime
    caption: str | None = None
    category: str
    photo_url: str | None = None
    photo_blurhash: str | None = None
    author_streak: int
    xp: int
    like_count: int
    comment_count: int


class CompletionOut(Schema):
    task: TaskOut
    post: PostSummaryOut | None = None
    awards: AwardsOut
    streak: StreakOut
    climb: dict | None = None
    badges_earned: list[BadgeOut] = []


class ProofOut(Schema):
    media_id: str
    url: str
    blurhash: str
    width: int
    height: int

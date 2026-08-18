import datetime as dt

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

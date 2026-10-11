import datetime as dt
from typing import Literal

from pydantic import Field

from app.core.schemas import Schema
from app.modules.tasks.schemas import TaskOut
from app.modules.users.schemas import UserOut


class ReportUserIn(Schema):
    reason: str = Field(min_length=1, max_length=120)


class ProofThumbOut(Schema):
    post_id: str
    url: str
    blurhash: str | None = None


class SharedTaskOut(Schema):
    id: str
    title: str


class ProfileOut(Schema):
    user: UserOut
    shared_task: SharedTaskOut | None = None
    quiet_days: int | None = None
    streak_at_risk: bool = False
    recent_proof: list[ProofThumbOut] = []
    follower_count: int = 0
    following_count: int = 0


class FollowOut(Schema):
    following: bool
    status: Literal["following", "requested", "not_following"]
    follower_count: int


class ContactsMatchIn(Schema):
    phone_hashes: list[str] = []
    email_hashes: list[str] = []


class NudgeIn(Schema):
    tone: Literal["kind", "competitive", "join"] = "kind"
    note: str | None = Field(default=None, max_length=280)


class NudgeOut(Schema):
    sent_to: UserOut
    tone: str
    # tone "join" has a side effect the others do not: it creates a shared task
    # on both lists for tomorrow.
    task: TaskOut | None = None


class FollowRequestOut(Schema):
    user: UserOut
    requested_at: dt.datetime | None = None

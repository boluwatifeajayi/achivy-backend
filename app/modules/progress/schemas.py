import datetime as dt

from app.core.schemas import Schema
from app.modules.users.schemas import UserOut


class StreakDayOut(Schema):
    date: dt.date
    done: bool
    is_today: bool


class StreakScreenOut(Schema):
    current: int
    best: int
    ends_at: dt.datetime
    week: list[StreakDayOut]
    level: int
    xp: int
    xp_for_next_level: int
    coins: int
    freezes_available: int


class LeagueEntryOut(Schema):
    rank: int
    user: UserOut
    xp: int


class LeagueOut(Schema):
    name: str
    ends_at: dt.datetime
    promote_above: int
    relegate_below: int
    entries: list[LeagueEntryOut]


class FreezeOut(Schema):
    freezes_available: int

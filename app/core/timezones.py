"""Local-day arithmetic.

The single most breakage-prone rule in the contract: streaks are day-based in
the user's own zone. Deriving "today" from a UTC timestamp breaks every streak
west of Greenwich the moment it passes local midnight, so every module asks
here instead of doing its own date maths.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def zone_of(timezone: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def local_today(timezone: str, now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(zone_of(timezone)).date()


def local_date_of(moment: datetime, timezone: str) -> date:
    """Which local day a UTC instant falls on."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(zone_of(timezone)).date()


def day_bounds(day: date, timezone: str) -> tuple[datetime, datetime]:
    """[start, end) of a local day, as UTC instants."""
    zone = zone_of(timezone)
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    return start.astimezone(UTC), end.astimezone(UTC)


def local_midnight(day: date, timezone: str) -> datetime:
    """The instant this local day ends, expressed in the user's own offset.

    The contract's example is 2026-08-19T00:00:00+01:00, not the same instant
    written as 23:00Z — the client renders "ends in 9h" from it, and a UTC
    rendering of a local midnight reads as the wrong time of day.
    """
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone_of(timezone))


def local_hour_of(moment: datetime, timezone: str) -> int:
    """Hour of day where the user is — what "before 7am" actually means."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(zone_of(timezone)).hour


def local_decimal_hour(moment: datetime, timezone: str) -> float:
    """Local time as a number: 10:30 is 10.5.

    Comparing a window this way handles the timezones offset by 30 or 45
    minutes, where "is it half past ten" is not a question about the clock's
    minute hand matching the server's.
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    local = moment.astimezone(zone_of(timezone))
    return local.hour + local.minute / 60

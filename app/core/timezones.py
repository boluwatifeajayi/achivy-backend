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
    """The instant this local day ends."""
    return day_bounds(day, timezone)[1]


def local_hour_of(moment: datetime, timezone: str) -> int:
    """Hour of day where the user is — what "before 7am" actually means."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(zone_of(timezone)).hour

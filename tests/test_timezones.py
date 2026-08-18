"""Local-day arithmetic — where streaks go wrong if anything here is sloppy."""

from datetime import UTC, date, datetime

from app.core.timezones import day_bounds, local_date_of, local_midnight, local_today


def test_a_utc_instant_is_a_different_day_in_different_zones():
    """23:30 UTC is already tomorrow in Auckland and still today in Lagos."""
    moment = datetime(2026, 8, 18, 23, 30, tzinfo=UTC)

    assert local_date_of(moment, "Africa/Lagos") == date(2026, 8, 19)  # UTC+1
    assert local_date_of(moment, "America/New_York") == date(2026, 8, 18)  # UTC-4
    assert local_date_of(moment, "Pacific/Auckland") == date(2026, 8, 19)  # UTC+12


def test_the_case_that_breaks_naive_streaks():
    """00:30 UTC. A UTC-derived 'today' says the 19th; in New York it is still
    the 18th, so a user completing a task there would lose their streak."""
    moment = datetime(2026, 8, 19, 0, 30, tzinfo=UTC)

    assert moment.date() == date(2026, 8, 19)
    assert local_date_of(moment, "America/New_York") == date(2026, 8, 18)


def test_day_bounds_are_local_midnight_to_local_midnight():
    start, end = day_bounds(date(2026, 8, 18), "Africa/Lagos")

    assert start == datetime(2026, 8, 17, 23, 0, tzinfo=UTC)
    assert end == datetime(2026, 8, 18, 23, 0, tzinfo=UTC)


def test_day_bounds_handle_a_dst_transition():
    """The clocks go back in London on 25 Oct 2026, making that day 25 hours."""
    start, end = day_bounds(date(2026, 10, 25), "Europe/London")

    assert (end - start).total_seconds() == 25 * 3600


def test_local_midnight_is_when_the_day_ends():
    assert local_midnight(date(2026, 8, 18), "UTC") == datetime(2026, 8, 19, tzinfo=UTC)


def test_an_unknown_zone_falls_back_to_utc_rather_than_crashing():
    assert local_today("Mars/Olympus", datetime(2026, 8, 18, 12, tzinfo=UTC)) == date(2026, 8, 18)

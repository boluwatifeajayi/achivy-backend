"""The wording of a push, which is the only part of it anyone reads."""

from datetime import date

import pytest

from app.modules.notifications import copy as phrasing

# What each call site promises to supply, and what it only sometimes has.
# A phrasing may lean on an "always" field freely; leaning on a "sometimes"
# field means that phrasing is skipped when the value is absent.
CONTRACT: dict[str, tuple[set[str], set[str]]] = {
    "MORNING_NUDGE": (set(), set()),
    "PENDING_REMINDER": ({"count", "first"}, {"others"}),
    "PENDING_REMINDER_ONE": ({"first"}, set()),
    "STREAK_AT_RISK": ({"streak"}, set()),
    "BADGE_EARNED": ({"label"}, set()),
    "NEW_FOLLOWER": ({"name"}, set()),
    "POST_REACTION": ({"name", "title"}, set()),
    "POST_COMMENT": ({"name", "title"}, set()),
    "FRIEND_COMPLETED": ({"name", "title"}, {"streak"}),
    "NUDGE_RECEIVED": ({"name", "note"}, set()),
    "CLIMB_PARTNER_LOGGED": ({"name", "title"}, set()),
    "CLIMB_INVITE": ({"name", "title"}, set()),
}

POOLS = [(name, pool) for name, pool in vars(phrasing).items() if name in CONTRACT]


def test_every_pool_is_covered():
    """A new pool must declare what it is given, or this file is decoration."""
    declared = {
        name for name, value in vars(phrasing).items() if name.isupper() and isinstance(value, list)
    }
    assert declared == set(CONTRACT), "a copy pool was added without a contract"


@pytest.mark.parametrize("name,pool", POOLS, ids=list(CONTRACT))
def test_no_phrasing_invents_a_field_nobody_passes(name, pool):
    """How "Day ." shipped: a phrasing asked for a streak the event never
    carried, and the gap rendered as nothing, leaving a word and a full stop."""
    always, sometimes = CONTRACT[name]
    for title, body in pool:
        asked = phrasing._fields_in(title) | phrasing._fields_in(body)
        unknown = asked - always - sometimes
        assert not unknown, f"{name} asks for {unknown}, which no call site supplies"


@pytest.mark.parametrize("name,pool", POOLS, ids=list(CONTRACT))
def test_reads_as_english_without_the_optional_fields(name, pool):
    """With only the guaranteed values, every phrasing still has to be a
    sentence — no leaked braces, no holes, no dangling punctuation."""
    always, _ = CONTRACT[name]
    given = {
        field: "12" if field in {"count", "others", "streak"} else "Something" for field in always
    }

    for seed in range(80):
        for part in phrasing.pick(pool, seed=str(seed), **given):
            assert part, f"{name} rendered an empty half"
            assert "{" not in part, f"{name} leaked a placeholder: {part!r}"
            assert "  " not in part, f"{name} has a hole in it: {part!r}"
            assert " ." not in part and " ," not in part, f"{name}: {part!r}"
            assert not part.startswith((".", ",", "-", "—", ":")), f"{name}: {part!r}"


def test_a_phrasing_that_needs_a_streak_is_skipped_without_one():
    """Someone on their first day has no streak to mention, so only the
    phrasings that never mention one are in the running."""
    streakless = {
        (
            t.format(name="Nathan", title="Morning workout").strip(),
            b.format(name="Nathan", title="Morning workout").strip(),
        )
        for t, b in phrasing.FRIEND_COMPLETED
        if "streak" not in t + b
    }
    without = {
        phrasing.pick(
            phrasing.FRIEND_COMPLETED, seed=str(n), name="Nathan", title="Morning workout"
        )
        for n in range(80)
    }
    assert without <= streakless
    assert len(without) >= 3, "and there are still several of them to choose from"

    with_streak = {
        phrasing.pick(
            phrasing.FRIEND_COMPLETED,
            seed=str(n),
            name="Nathan",
            title="Morning workout",
            streak=12,
        )
        for n in range(80)
    }
    assert any("12" in body or "12" in title for title, body in with_streak)


def test_consecutive_events_do_not_read_identically():
    """Seeded on the notification, not on the reader and the date.

    Seeding on the day meant every friend who finished something today was
    announced in the same sentence, over and over.
    """
    wordings = {
        phrasing.pick(
            phrasing.FRIEND_COMPLETED, seed=f"notif_{n}", name="Nathan", title="Workout", streak=4
        )
        for n in range(12)
    }
    assert len(wordings) >= 4, f"only {len(wordings)} phrasings across 12 events"


def test_the_same_notification_always_reads_the_same():
    """A retried push must not arrive worded differently from the first try."""
    args = dict(seed="notif_a", label="First Step")
    assert phrasing.pick(phrasing.BADGE_EARNED, **args) == phrasing.pick(
        phrasing.BADGE_EARNED, **args
    )


def test_a_daily_nudge_changes_from_one_day_to_the_next():
    """The scheduled ones stay seeded on the day, which is right for them."""
    mornings = {
        phrasing.pick(phrasing.MORNING_NUDGE, seed="user_1", day=date(2026, 3, d))
        for d in range(1, 15)
    }
    assert len(mornings) >= 3

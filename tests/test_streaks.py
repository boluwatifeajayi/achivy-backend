"""Multi-day streak behaviour, seeded through the database."""

from datetime import date, timedelta

from sqlalchemy import select

from app.modules.progress.models import StreakDay
from app.modules.users.models import User


async def seed_streak(session, user_id: str, days: list[date], current: int):
    for day in days:
        session.add(StreakDay(user_id=user_id, local_date=day, source="completion"))
    user = await session.get(User, user_id)
    user.streak = current
    user.best_streak = max(user.best_streak, current)
    await session.commit()


async def make_and_complete(client, auth, title="t"):
    task = (
        await client.post("/v1/tasks", json={"title": title, "category": "social"}, headers=auth)
    ).json()
    return (await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=auth)).json()


async def test_yesterday_kept_means_the_streak_continues(client, registered, session):
    today = date.today()
    await seed_streak(session, registered["user"]["id"], [today - timedelta(days=1)], current=1)

    body = await make_and_complete(client, registered["auth"])

    assert body["streak"]["current"] == 2
    assert body["streak"]["extendedToday"] is True


async def test_a_missed_day_resets_to_zero(client, registered, session):
    """A gap resets rather than decrements. The Streak Freeze item in the shop
    only makes sense against a hard reset."""
    today = date.today()
    await seed_streak(
        session,
        registered["user"]["id"],
        [today - timedelta(days=5), today - timedelta(days=4)],
        current=12,
    )

    body = await make_and_complete(client, registered["auth"])

    assert body["streak"]["current"] == 1, "the run restarts"
    assert body["streak"]["best"] == 12, "the personal best survives"


async def test_a_long_run_keeps_counting(client, registered, session):
    today = date.today()
    history = [today - timedelta(days=n) for n in range(1, 7)]
    await seed_streak(session, registered["user"]["id"], history, current=6)

    body = await make_and_complete(client, registered["auth"])

    assert body["streak"]["current"] == 7


async def test_seventh_day_pays_a_milestone_bonus(client, registered, session):
    today = date.today()
    await seed_streak(
        session,
        registered["user"]["id"],
        [today - timedelta(days=n) for n in range(1, 7)],
        current=6,
    )

    body = await make_and_complete(client, registered["auth"])

    # 5 for the completion plus 50 for reaching a 7-day milestone.
    assert body["awards"]["coinsEarned"] == 55
    assert "week-one" in {b["key"] for b in body["badgesEarned"]}


async def test_uncomplete_walks_the_streak_back(client, registered, session):
    today = date.today()
    await seed_streak(session, registered["user"]["id"], [today - timedelta(days=1)], current=1)
    body = await make_and_complete(client, registered["auth"])
    assert body["streak"]["current"] == 2

    task_id = body["task"]["id"]
    reversed_body = (
        await client.post(f"/v1/tasks/{task_id}/uncomplete", headers=registered["auth"])
    ).json()

    # Today's day row is gone, but yesterday's run is still alive.
    assert reversed_body["streak"]["current"] == 1

    rows = await session.execute(
        select(StreakDay.local_date).where(StreakDay.user_id == registered["user"]["id"])
    )
    assert today not in set(rows.scalars())


async def test_a_second_completion_today_keeps_the_day_after_one_is_undone(client, registered):
    """Undoing one of two completions must not remove the day itself."""
    first = await make_and_complete(client, registered["auth"], title="a")
    await make_and_complete(client, registered["auth"], title="b")

    body = (
        await client.post(f"/v1/tasks/{first['task']['id']}/uncomplete", headers=registered["auth"])
    ).json()

    assert body["streak"]["current"] == 1, "the other completion still holds the day"

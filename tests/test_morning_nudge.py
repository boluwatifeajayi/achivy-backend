"""The 9am nudge when the day's list is empty."""

from datetime import UTC, date, datetime, timedelta

import pytest

JOB = {"X-Internal-Token": "dev-job-token"}


@pytest.fixture
def pushes():
    from app.adapters.push import get_push_sender

    sender = get_push_sender()
    sender.sent.clear()
    yield sender.sent
    sender.sent.clear()


def zone_where_it_is_now(hour: int) -> str:
    """Pick a real timezone in which the local hour is currently `hour`, so the
    test exercises the same comparison the job makes rather than mocking it."""
    from zoneinfo import ZoneInfo, available_timezones

    now = datetime.now(UTC)
    for name in sorted(available_timezones()):
        if now.astimezone(ZoneInfo(name)).hour == hour:
            return name
    raise AssertionError(f"no timezone is currently at {hour}:00")


async def run_hourly(client):
    response = await client.post("/v1/internal/jobs/tick?scope=frequent", headers=JOB)
    assert response.status_code == 200, response.text
    return response.json()["jobs"]["morning-nudge"]


async def put_user_at(session, user_id, hour):
    from app.modules.users.models import User

    user = await session.get(User, user_id)
    user.timezone = zone_where_it_is_now(hour)
    await session.commit()
    return user


async def test_an_empty_morning_gets_a_nudge(client, registered, session, pushes):
    await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[m]", "platform": "ios"},
        headers=registered["auth"],
    )
    await put_user_at(session, registered["user"]["id"], 9)

    result = await run_hourly(client)

    assert result["nudged"] == 1
    assert len(pushes) == 1
    assert pushes[0].title == "Nothing on today's list"
    assert pushes[0].data["type"] == "day_not_started"


async def test_it_does_not_fire_at_other_hours(client, registered, session, pushes):
    await put_user_at(session, registered["user"]["id"], 14)

    result = await run_hourly(client)

    assert result["nudged"] == 0
    assert pushes == []


async def test_someone_who_has_planned_their_day_is_left_alone(client, registered, session, pushes):
    """Having planned the day is the whole point of the nudge, so doing it
    should stop the nudge."""
    # Timezone first: scheduled_on is resolved when the task is created, so
    # moving someone afterwards would file it under the wrong local day.
    await put_user_at(session, registered["user"]["id"], 9)
    await client.post(
        "/v1/tasks",
        json={"title": "Swim 20 laps", "category": "health"},
        headers=registered["auth"],
    )

    result = await run_hourly(client)

    assert result["nudged"] == 0
    assert pushes == []


async def test_a_task_on_another_day_does_not_count(client, registered, session, pushes):
    user = await put_user_at(session, registered["user"]["id"], 9)
    # "Tomorrow" has to be tomorrow where the user is, not where the test runs.
    from app.core.timezones import local_today

    tomorrow = (local_today(user.timezone) + timedelta(days=1)).isoformat()
    await client.post(
        "/v1/tasks",
        json={"title": "later", "category": "work", "date": tomorrow},
        headers=registered["auth"],
    )

    result = await run_hourly(client)

    assert result["nudged"] == 1, "today is still empty"


async def test_it_only_fires_once_a_day(client, registered, session, pushes):
    await put_user_at(session, registered["user"]["id"], 9)

    first = await run_hourly(client)
    second = await run_hourly(client)

    assert first["nudged"] == 1
    assert second["nudged"] == 0, "the collapse bucket is the once-a-day cap"


async def test_a_dormant_account_is_not_nudged(client, registered, session, pushes):
    """A daily push into an abandoned inbox is spam."""
    from app.modules.users.models import User

    user = await put_user_at(session, registered["user"]["id"], 9)
    user.created_at = datetime.now(UTC) - timedelta(days=120)
    await session.commit()

    result = await run_hourly(client)

    assert result["nudged"] == 0
    assert isinstance(user, User)


async def test_an_old_account_that_is_still_active_is_nudged(client, registered, session, pushes):
    """Old is not the same as gone: someone who completed something last week
    still wants their morning nudge."""
    from app.modules.tasks.models import Task, TaskCompletion
    from app.modules.users.models import User

    user = await put_user_at(session, registered["user"]["id"], 9)
    user.created_at = datetime.now(UTC) - timedelta(days=120)

    past = Task(
        user_id=user.id,
        title="last week",
        category="work",
        xp=25,
        scheduled_on=date.today() - timedelta(days=3),
        completed=True,
    )
    session.add(past)
    await session.flush()
    session.add(
        TaskCompletion(
            task_id=past.id,
            user_id=user.id,
            completed_at=datetime.now(UTC) - timedelta(days=3),
            local_date=date.today() - timedelta(days=3),
            xp_awarded=35,
        )
    )
    await session.commit()

    result = await run_hourly(client)

    assert result["nudged"] == 1
    assert isinstance(user, User)


async def test_a_deleted_account_is_not_nudged(client, registered, session, pushes):
    await put_user_at(session, registered["user"]["id"], 9)
    await client.delete("/v1/account", headers=registered["auth"])

    result = await run_hourly(client)

    assert result["nudged"] == 0


async def test_the_notification_is_readable_in_the_app_too(client, registered, session):
    await put_user_at(session, registered["user"]["id"], 9)
    await run_hourly(client)

    inbox = (await client.get("/v1/notifications", headers=registered["auth"])).json()
    row = next(n for n in inbox["data"] if n["type"] == "day_not_started")
    assert row["actors"] == [], "nobody did this to you"
    assert row["target"]["type"] == "user"

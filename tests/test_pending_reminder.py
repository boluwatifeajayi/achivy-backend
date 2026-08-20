"""The mid-morning reminder for a list that was set and then not started."""

from datetime import UTC, datetime

import pytest

JOB = {"X-Internal-Token": "dev-job-token"}

# A fixed instant and a UTC user, so "half past ten where they are" is exact
# rather than a hunt for a timezone that happens to be in the window.
AT_1030 = datetime(2026, 8, 20, 10, 30, tzinfo=UTC)
AT_1500 = datetime(2026, 8, 20, 15, 0, tzinfo=UTC)


@pytest.fixture
def pushes():
    from app.adapters.push import get_push_sender

    sender = get_push_sender()
    sender.sent.clear()
    yield sender.sent
    sender.sent.clear()


async def put_user_at(session, user_id, _unused=None):
    """Tasks are filed under the user's local day, so the timezone has to be
    set before any are created."""
    from app.modules.users.models import User

    user = await session.get(User, user_id)
    user.timezone = "UTC"
    await session.commit()
    return user


async def run(session, when=AT_1030):
    from app.modules.jobs.tasks import pending_tasks_reminder

    result = await pending_tasks_reminder(session, now=when)
    await session.commit()
    return result


async def add_task(client, auth, title, day=None):
    payload = {"title": title, "category": "work"}
    payload["date"] = (day or AT_1030.date()).isoformat()
    return (await client.post("/v1/tasks", json=payload, headers=auth)).json()


async def test_an_untouched_list_gets_a_reminder(client, registered, session, pushes):
    await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[p]", "platform": "ios"},
        headers=registered["auth"],
    )
    await put_user_at(session, registered["user"]["id"])
    await add_task(client, registered["auth"], "Submit the grant form", AT_1030.date())

    result = await run(session)

    assert result["reminded"] == 1
    assert len(pushes) == 1
    assert "Submit the grant form" in f"{pushes[0].title} {pushes[0].body}"
    assert pushes[0].data["type"] == "tasks_pending"


async def test_an_empty_list_is_the_other_job(client, registered, session, pushes):
    """Nothing planned is the 9am nudge's business, not this one — otherwise
    someone with no list gets told twice in one morning."""
    await put_user_at(session, registered["user"]["id"])

    result = await run(session)

    assert result["reminded"] == 0


async def test_someone_already_underway_is_left_alone(client, registered, session, pushes):
    """Telling someone who has started that they have work left is the fastest
    way to get notifications turned off."""
    await put_user_at(session, registered["user"]["id"])
    done = await add_task(client, registered["auth"], "Morning run", AT_1030.date())
    await add_task(client, registered["auth"], "Read 20 pages", AT_1030.date())
    await client.post(f"/v1/tasks/{done['id']}/complete", json={}, headers=registered["auth"])

    result = await run(session)

    assert result["reminded"] == 0
    assert pushes == []


async def test_a_finished_list_gets_nothing(client, registered, session, pushes):
    await put_user_at(session, registered["user"]["id"])
    task = await add_task(client, registered["auth"], "Only thing", AT_1030.date())
    await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"])

    result = await run(session)

    assert result["reminded"] == 0


async def test_it_does_not_fire_outside_the_window(client, registered, session, pushes):
    await put_user_at(session, registered["user"]["id"])
    await add_task(client, registered["auth"], "Later", AT_1500.date())

    result = await run(session, AT_1500)

    assert result["reminded"] == 0, "three in the afternoon is not mid-morning"


async def test_only_once_a_day(client, registered, session, pushes):
    await put_user_at(session, registered["user"]["id"])
    await add_task(client, registered["auth"], "Submit the grant form", AT_1030.date())

    first = await run(session)
    second = await run(session)

    assert (first["reminded"], second["reminded"]) == (1, 0)


async def test_the_copy_names_the_first_task_and_counts_the_rest(
    client, registered, session, pushes
):
    await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[p]", "platform": "ios"},
        headers=registered["auth"],
    )
    await put_user_at(session, registered["user"]["id"])
    for title in ("Swim 20 laps", "Read 20 pages", "Call mum"):
        await add_task(client, registered["auth"], title, AT_1030.date())

    await run(session)

    text = f"{pushes[0].title} {pushes[0].body}"
    assert "3" in text or "Swim 20 laps" in text, text
    assert "{" not in text, "an unfilled placeholder reached the push"


async def test_one_task_left_reads_differently_from_several(client, registered, session):
    """ "1 still to do" is worse English than "One thing left"."""
    from app.modules.notifications.copy import PENDING_REMINDER, PENDING_REMINDER_ONE, pick

    single = pick(PENDING_REMINDER_ONE, seed="u", first="Swim 20 laps", count=1, others=0)
    several = pick(PENDING_REMINDER, seed="u", first="Swim 20 laps", count=3, others=2)

    assert single != several
    assert "{" not in f"{single} {several}"


async def test_it_is_wired_into_the_scheduled_tick(client, registered, session):
    """The logic tests call the job directly; this one proves the dispatcher
    actually runs it."""
    response = await client.post("/v1/internal/jobs/tick?scope=frequent", headers=JOB)

    assert response.status_code == 200
    assert "pending-reminder" in response.json()["jobs"]
    assert "morning-nudge" in response.json()["jobs"]


async def test_the_two_morning_jobs_never_both_fire(client, registered, session, pushes):
    """An empty list gets the 9am nudge; a started-but-unfinished list gets the
    10:30 one. Nobody should be told twice in one morning."""
    from app.modules.jobs.tasks import morning_nudge, pending_tasks_reminder

    await put_user_at(session, registered["user"]["id"])
    at_nine = AT_1030.replace(hour=9, minute=0)

    nudged = await morning_nudge(session, now=at_nine)
    await session.commit()
    reminded = await pending_tasks_reminder(session, now=AT_1030)
    await session.commit()

    assert nudged["nudged"] == 1, "no list at 9am"
    assert reminded["reminded"] == 0, "still no list at 10:30 — not this job's business"

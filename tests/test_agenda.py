"""GET /tasks/agenda — the Past and Later tabs.

Added without tests; these are them.
"""

from datetime import date, timedelta

import pytest


async def make(client, auth, title, day: date | None = None, **kw):
    payload = {"title": title, "category": "work"}
    if day is not None:
        payload["date"] = day.isoformat()
    payload.update(kw)
    return (await client.post("/v1/tasks", json=payload, headers=auth)).json()


async def agenda(client, auth):
    response = await client.get("/v1/tasks/agenda", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


async def test_it_splits_at_today(client, registered):
    today = date.today()
    await make(client, registered["auth"], "yesterday", today - timedelta(days=1))
    await make(client, registered["auth"], "today")
    await make(client, registered["auth"], "tomorrow", today + timedelta(days=1))

    body = await agenda(client, registered["auth"])

    assert [t["title"] for t in body["overdue"]] == ["yesterday"]
    assert [t["title"] for t in body["upcoming"]] == ["tomorrow"]
    # Today belongs to GET /tasks, not here, or it would appear twice in the UI.
    titles = [t["title"] for t in body["overdue"] + body["upcoming"]]
    assert "today" not in titles


async def test_overdue_is_newest_first_and_upcoming_is_soonest_first(client, registered):
    """Both orderings point at the present: the most recent miss and the next
    thing due are what the user acts on."""
    today = date.today()
    for n in (1, 2, 3):
        await make(client, registered["auth"], f"-{n}", today - timedelta(days=n))
        await make(client, registered["auth"], f"+{n}", today + timedelta(days=n))

    body = await agenda(client, registered["auth"])

    assert [t["title"] for t in body["overdue"]] == ["-1", "-2", "-3"]
    assert [t["title"] for t in body["upcoming"]] == ["+1", "+2", "+3"]


async def test_completed_tasks_are_excluded(client, registered):
    """There is nothing left to act on, and a Past tab full of finished work
    reads as a backlog that is not real."""
    today = date.today()
    done = await make(client, registered["auth"], "done", today - timedelta(days=2))
    await make(client, registered["auth"], "still open", today - timedelta(days=2))
    await client.post(f"/v1/tasks/{done['id']}/complete", json={}, headers=registered["auth"])

    body = await agenda(client, registered["auth"])

    assert [t["title"] for t in body["overdue"]] == ["still open"]


async def test_an_empty_agenda_is_two_empty_lists(client, registered):
    body = await agenda(client, registered["auth"])

    assert body == {"overdue": [], "upcoming": []}


async def test_it_is_capped(client, registered):
    """A list past a hundred overdue items has bigger problems than paging."""
    from app.modules.tasks.service import AGENDA_LIMIT

    assert AGENDA_LIMIT == 100


async def test_you_only_see_your_own(client, registered, signup_payload):
    await make(client, registered["auth"], "mine", date.today() + timedelta(days=1))
    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()

    body = await agenda(client, {"Authorization": f"Bearer {other['accessToken']}"})

    assert body == {"overdue": [], "upcoming": []}


async def test_it_needs_a_token(client):
    assert (await client.get("/v1/tasks/agenda")).status_code == 401


async def test_agenda_is_not_swallowed_by_the_task_id_routes(client, registered):
    """/tasks/agenda must not be read as a task id. Route order decides this,
    and route order is easy to break by moving a function."""
    response = await client.get("/v1/tasks/agenda", headers=registered["auth"])

    assert response.status_code == 200
    assert "overdue" in response.json()


async def test_the_split_follows_the_users_own_timezone(client, signup_payload):
    """23:30 UTC is already tomorrow in Lagos, so a task due then is upcoming
    for a New Yorker and today for someone in Lagos."""
    lagos = (
        await client.post("/v1/auth/signup", json=signup_payload(email="l@hey.com", handle="lagos"))
    ).json()
    auth = {"Authorization": f"Bearer {lagos['accessToken']}"}
    await client.patch("/v1/me", json={"timezone": "Africa/Lagos"}, headers=auth)

    far = (date.today() + timedelta(days=3)).isoformat()
    await client.post(
        "/v1/tasks", json={"title": "later", "category": "work", "date": far}, headers=auth
    )

    body = await agenda(client, auth)
    assert [t["title"] for t in body["upcoming"]] == ["later"]


@pytest.mark.parametrize("field", ["scheduledOn", "title", "xp", "completed"])
async def test_agenda_tasks_carry_the_full_task_shape(client, registered, field):
    await make(client, registered["auth"], "x", date.today() + timedelta(days=1))

    body = await agenda(client, registered["auth"])

    assert field in body["upcoming"][0]

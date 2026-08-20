"""Climbs: progress, pace, partners, watchers, and the link to tasks."""

from datetime import date, timedelta

import pytest


async def make_climb(client, auth, **kw):
    payload = {"title": "Half marathon", "category": "fitness", "target": 40, "unit": "runs"}
    payload.update(kw)
    return (await client.post("/v1/climbs", json=payload, headers=auth)).json()


@pytest.fixture
async def theo(client, signup_payload):
    body = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()
    return {"user": body["user"], "auth": {"Authorization": f"Bearer {body['accessToken']}"}}


async def test_create_returns_the_climb(client, registered):
    climb = await make_climb(client, registered["auth"])

    assert climb["current"] == 0
    assert climb["target"] == 40
    assert climb["unit"] == "runs"
    assert climb["shared"] is None
    assert climb["weeksLeft"] is None, "no deadline, nothing to count down"
    assert climb["onPace"] is None, "you cannot be behind without a deadline"


async def test_pace_needs_a_deadline(client, registered):
    finish = (date.today() + timedelta(weeks=10)).isoformat()

    climb = await make_climb(client, registered["auth"], finishBy=finish)

    assert climb["weeksLeft"] == 10
    # Day one, nothing elapsed and nothing done: that is on pace, not behind.
    assert climb["onPace"] == "on pace"


async def test_getting_ahead_of_schedule_shows(client, registered):
    finish = (date.today() + timedelta(weeks=10)).isoformat()
    climb = await make_climb(client, registered["auth"], target=40, finishBy=finish)

    await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 20}, headers=registered["auth"]
    )
    body = (await client.get(f"/v1/climbs/{climb['id']}", headers=registered["auth"])).json()

    assert body["onPace"] == "ahead", "half the target on day one"


async def test_a_past_deadline_with_work_left_is_behind(client, registered):
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    climb = await make_climb(client, registered["auth"], target=40, finishBy=yesterday)

    assert climb["weeksLeft"] == 0
    assert climb["onPace"] == "behind"


async def test_logging_a_session_moves_progress(client, registered):
    climb = await make_climb(client, registered["auth"])

    response = await client.post(
        f"/v1/climbs/{climb['id']}/sessions",
        json={"amount": 3, "note": "legs, badly"},
        headers=registered["auth"],
    )

    assert response.status_code == 200
    assert response.json()["climb"]["current"] == 3


async def test_progress_is_clamped_at_the_target(client, registered):
    climb = await make_climb(client, registered["auth"], target=5)

    body = (
        await client.post(
            f"/v1/climbs/{climb['id']}/sessions", json={"amount": 99}, headers=registered["auth"]
        )
    ).json()

    assert body["climb"]["current"] == 5, "never exceed the target"


async def test_sessions_are_idempotent(client, registered):
    climb = await make_climb(client, registered["auth"])
    headers = {**registered["auth"], "Idempotency-Key": "log-once"}

    first = await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 1}, headers=headers
    )
    second = await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 1}, headers=headers
    )

    assert first.json() == second.json()
    assert first.json()["climb"]["current"] == 1


async def test_milestones_fire_when_passed(client, registered):
    climb = await make_climb(
        client,
        registered["auth"],
        milestones=[{"label": "10k long run", "atValue": 10}, {"label": "15k", "atValue": 15}],
    )
    assert [m["next"] for m in climb["milestones"]] == [True, False]

    body = (
        await client.post(
            f"/v1/climbs/{climb['id']}/sessions", json={"amount": 10}, headers=registered["auth"]
        )
    ).json()

    assert body["milestoneReached"]["label"] == "10k long run"
    assert [m["next"] for m in body["climb"]["milestones"]] == [False, True]


async def test_target_cannot_drop_below_progress(client, registered):
    climb = await make_climb(client, registered["auth"])
    await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 10}, headers=registered["auth"]
    )

    response = await client.patch(
        f"/v1/climbs/{climb['id']}", json={"target": 5}, headers=registered["auth"]
    )

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "target"


async def test_a_private_climb_is_404_not_403(client, registered, theo):
    """Where existence itself is private, 403 would confirm it exists."""
    climb = await make_climb(client, registered["auth"], visibility="private")

    response = await client.get(f"/v1/climbs/{climb['id']}", headers=theo["auth"])

    assert response.status_code == 404


async def test_a_partner_climb_starts_as_an_invitation(client, registered, theo):
    climb = await make_climb(
        client, registered["auth"], visibility="partner", partnerUserId=theo["user"]["id"]
    )

    assert climb["shared"]["status"] == "invited"
    assert climb["shared"]["theirs"] == 0
    assert climb["shared"]["partner"]["handle"] == "theo"


async def test_logging_a_session_accepts_the_invitation(client, registered, theo):
    """Doing the work answers the invitation more clearly than a button.

    This used to 403, and in production it meant a partner who logged a
    session lost it and stayed stuck on "invited" — the owner saw them on
    zero, as if it had never saved.
    """
    climb = await make_climb(
        client, registered["auth"], visibility="partner", partnerUserId=theo["user"]["id"]
    )

    logged = await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 2}, headers=theo["auth"]
    )

    assert logged.status_code == 200
    owner_view = (await client.get(f"/v1/climbs/{climb['id']}", headers=registered["auth"])).json()
    assert owner_view["shared"]["status"] == "accepted"
    assert owner_view["shared"]["theirs"] == 2, "the owner sees the partner's work"
    assert owner_view["current"] == 2


async def test_a_stranger_still_cannot_log(client, registered, theo, signup_payload):
    """Implicit acceptance is for people who were invited, not anyone."""
    climb = await make_climb(client, registered["auth"])
    stranger = (
        await client.post("/v1/auth/signup", json=signup_payload(email="s@hey.com", handle="rosa"))
    ).json()

    response = await client.post(
        f"/v1/climbs/{climb['id']}/sessions",
        json={"amount": 1},
        headers={"Authorization": f"Bearer {stranger['accessToken']}"},
    )

    assert response.status_code == 403


async def test_declining_still_keeps_them_out(client, registered, theo):
    """An explicit no is not overridden by the implicit yes."""
    climb = await make_climb(
        client, registered["auth"], visibility="partner", partnerUserId=theo["user"]["id"]
    )
    await client.post(f"/v1/climbs/{climb['id']}/invitation?accept=false", headers=theo["auth"])

    response = await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 1}, headers=theo["auth"]
    )

    assert response.status_code == 403


async def test_shared_contributions_add_up_to_current(client, registered, theo):
    """mine + theirs == current, from one source, so they cannot drift."""
    climb = await make_climb(
        client, registered["auth"], visibility="partner", partnerUserId=theo["user"]["id"]
    )
    await client.post(f"/v1/climbs/{climb['id']}/invitation?accept=true", headers=theo["auth"])

    await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 4}, headers=registered["auth"]
    )
    await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 3}, headers=theo["auth"]
    )

    mine_view = (await client.get(f"/v1/climbs/{climb['id']}", headers=registered["auth"])).json()
    their_view = (await client.get(f"/v1/climbs/{climb['id']}", headers=theo["auth"])).json()

    assert mine_view["shared"]["mine"] == 4
    assert mine_view["shared"]["theirs"] == 3
    assert mine_view["current"] == 7
    # Perspective belongs to the reader: Theo's "mine" is his own 3.
    assert their_view["shared"]["mine"] == 3
    assert their_view["shared"]["theirs"] == 4


async def test_declining_an_invitation_keeps_them_out(client, registered, theo):
    climb = await make_climb(
        client, registered["auth"], visibility="partner", partnerUserId=theo["user"]["id"]
    )

    await client.post(f"/v1/climbs/{climb['id']}/invitation?accept=false", headers=theo["auth"])
    response = await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 1}, headers=theo["auth"]
    )

    assert response.status_code == 403


async def test_completing_a_linked_task_moves_the_climb(client, registered):
    climb = await make_climb(client, registered["auth"])
    task = (
        await client.post(
            "/v1/tasks",
            json={"title": "Long run", "category": "fitness", "climbId": climb["id"]},
            headers=registered["auth"],
        )
    ).json()

    body = (
        await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"])
    ).json()

    assert body["climb"]["id"] == climb["id"]
    assert body["climb"]["current"] == 1


async def test_uncompleting_walks_the_climb_back(client, registered):
    climb = await make_climb(client, registered["auth"])
    task = (
        await client.post(
            "/v1/tasks",
            json={"title": "Long run", "category": "fitness", "climbId": climb["id"]},
            headers=registered["auth"],
        )
    ).json()
    await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"])

    await client.post(f"/v1/tasks/{task['id']}/uncomplete", headers=registered["auth"])

    after = (await client.get(f"/v1/climbs/{climb['id']}", headers=registered["auth"])).json()
    assert after["current"] == 0


async def test_a_task_pointing_at_a_missing_climb_still_completes(client, registered):
    """A broken link must not block the completion itself."""
    task = (
        await client.post(
            "/v1/tasks",
            json={"title": "Run", "category": "fitness", "climbId": "does-not-exist"},
            headers=registered["auth"],
        )
    ).json()

    response = await client.post(
        f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"]
    )

    assert response.status_code == 200
    assert response.json()["climb"] is None


async def test_filters_separate_solo_from_shared(client, registered, theo):
    await make_climb(client, registered["auth"], title="Solo")
    await make_climb(
        client,
        registered["auth"],
        title="Together",
        visibility="partner",
        partnerUserId=theo["user"]["id"],
    )

    mine = (await client.get("/v1/climbs?filter=mine", headers=registered["auth"])).json()
    roped = (await client.get("/v1/climbs?filter=roped-in", headers=registered["auth"])).json()

    assert [c["title"] for c in mine] == ["Solo"]
    assert [c["title"] for c in roped] == ["Together"]


async def test_watchers_can_be_added_and_removed(client, registered, theo):
    climb = await make_climb(client, registered["auth"])

    await client.post(
        f"/v1/climbs/{climb['id']}/watchers",
        json={"userIds": [theo["user"]["id"]]},
        headers=registered["auth"],
    )
    with_watcher = (
        await client.get(f"/v1/climbs/{climb['id']}", headers=registered["auth"])
    ).json()

    await client.delete(
        f"/v1/climbs/{climb['id']}/watchers/{theo['user']['id']}", headers=registered["auth"]
    )
    without = (await client.get(f"/v1/climbs/{climb['id']}", headers=registered["auth"])).json()

    assert [w["handle"] for w in with_watcher["watchers"]] == ["theo"]
    assert without["watchers"] == []


async def test_only_the_owner_can_edit(client, registered, theo):
    climb = await make_climb(client, registered["auth"])

    response = await client.patch(
        f"/v1/climbs/{climb['id']}", json={"title": "Mine now"}, headers=theo["auth"]
    )

    assert response.status_code == 403

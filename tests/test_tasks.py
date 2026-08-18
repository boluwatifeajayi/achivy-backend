"""Tasks and the Today list."""

from datetime import date, timedelta


async def create(client, auth, **overrides):
    payload = {"title": "Swim 20 laps", "category": "health"}
    payload.update(overrides)
    return await client.post("/v1/tasks", json=payload, headers=auth)


async def test_create_returns_the_task(client, registered):
    response = await create(client, registered["auth"])

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Swim 20 laps"
    assert body["completed"] is False
    assert body["allDay"] is True
    assert body["dueAt"] is None, "Anytime is dueAt null plus allDay true"


async def test_server_decides_xp_not_the_client(client, registered):
    """A modified client must not be able to award itself whatever it likes."""
    response = await create(client, registered["auth"], xp=9999, category="fitness")

    assert response.json()["xp"] == 35


async def test_proof_pays_more(client, registered):
    plain = (await create(client, registered["auth"], category="fitness")).json()
    with_proof = (
        await create(client, registered["auth"], category="fitness", requiresProof=True)
    ).json()

    assert with_proof["xp"] == plain["xp"] + 10


async def test_xp_tiers_by_category(client, registered):
    quick = (await create(client, registered["auth"], category="social")).json()
    standard = (await create(client, registered["auth"], category="work")).json()
    effort = (await create(client, registered["auth"], category="education")).json()

    assert (quick["xp"], standard["xp"], effort["xp"]) == (15, 25, 35)


async def test_unknown_category_is_rejected(client, registered):
    response = await create(client, registered["auth"], category="procrastination")

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "category"


async def test_today_lists_only_today(client, registered):
    await create(client, registered["auth"], title="today")
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    await create(client, registered["auth"], title="tomorrow", date=tomorrow)

    response = await client.get("/v1/tasks", headers=registered["auth"])

    titles = [t["title"] for t in response.json()["tasks"]]
    assert titles == ["today"]


async def test_explicit_date_selects_the_day(client, registered):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    await create(client, registered["auth"], title="tomorrow", date=tomorrow)

    response = await client.get(f"/v1/tasks?date={tomorrow}", headers=registered["auth"])

    body = response.json()
    assert body["date"] == tomorrow
    assert [t["title"] for t in body["tasks"]] == ["tomorrow"]


async def test_timed_task_lands_on_the_day_its_due_time_falls_on(client, registered):
    """A task due at 07:00 tomorrow belongs to tomorrow, not to today."""
    tomorrow = date.today() + timedelta(days=1)
    await create(
        client,
        registered["auth"],
        title="early swim",
        dueAt=f"{tomorrow.isoformat()}T07:00:00Z",
        allDay=False,
    )

    today = await client.get("/v1/tasks", headers=registered["auth"])
    later = await client.get(f"/v1/tasks?date={tomorrow.isoformat()}", headers=registered["auth"])

    assert today.json()["tasks"] == []
    assert [t["title"] for t in later.json()["tasks"]] == ["early swim"]


async def test_summary_counts(client, registered):
    await create(client, registered["auth"], title="a")
    await create(client, registered["auth"], title="b")

    summary = (await client.get("/v1/tasks", headers=registered["auth"])).json()["summary"]

    assert summary["total"] == 2
    assert summary["completed"] == 0
    assert summary["xpEarned"] == 0
    assert summary["comboMultiplier"] == 1
    assert summary["comboExpiresAt"] is None, "null when no combo is running"


async def test_empty_day_is_an_empty_list_not_an_error(client, registered):
    response = await client.get("/v1/tasks?date=2030-01-01", headers=registered["auth"])

    assert response.status_code == 200
    assert response.json()["tasks"] == []


async def test_patch_recomputes_xp(client, registered):
    task = (await create(client, registered["auth"], category="social")).json()
    assert task["xp"] == 15

    response = await client.patch(
        f"/v1/tasks/{task['id']}", json={"category": "fitness"}, headers=registered["auth"]
    )

    assert response.json()["xp"] == 35


async def test_patch_leaves_omitted_fields_alone(client, registered):
    task = (await create(client, registered["auth"], requiresProof=True)).json()

    response = await client.patch(
        f"/v1/tasks/{task['id']}", json={"title": "Swim 40 laps"}, headers=registered["auth"]
    )

    body = response.json()
    assert body["title"] == "Swim 40 laps"
    assert body["requiresProof"] is True


async def test_delete_removes_the_task(client, registered):
    task = (await create(client, registered["auth"])).json()

    deleted = await client.delete(f"/v1/tasks/{task['id']}", headers=registered["auth"])
    after = await client.get("/v1/tasks", headers=registered["auth"])

    assert deleted.status_code == 204
    assert after.json()["tasks"] == []


async def test_cannot_touch_someone_elses_task(client, registered, signup_payload):
    task = (await create(client, registered["auth"])).json()
    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()
    other_auth = {"Authorization": f"Bearer {other['accessToken']}"}

    # 404, not 403: whether it exists is not their business either.
    assert (await client.get("/v1/tasks", headers=other_auth)).json()["tasks"] == []
    assert (
        await client.patch(f"/v1/tasks/{task['id']}", json={"title": "x"}, headers=other_auth)
    ).status_code == 404
    assert (await client.delete(f"/v1/tasks/{task['id']}", headers=other_auth)).status_code == 404


async def test_tasks_require_authentication(client):
    assert (await client.get("/v1/tasks")).status_code == 401
    assert (await client.post("/v1/tasks", json={"title": "x"})).status_code == 401


async def test_lagos_and_new_york_get_different_today_lists(client, signup_payload):
    """The same UTC instant is a different local day either side of the
    Atlantic. 23:30 UTC on the 18th is already the 19th in Lagos and still the
    18th in New York, so the identical task must appear on different days.
    """
    lagos = (
        await client.post("/v1/auth/signup", json=signup_payload(email="l@hey.com", handle="lagos"))
    ).json()
    ny = (
        await client.post("/v1/auth/signup", json=signup_payload(email="n@hey.com", handle="nyc"))
    ).json()
    lagos_auth = {"Authorization": f"Bearer {lagos['accessToken']}"}
    ny_auth = {"Authorization": f"Bearer {ny['accessToken']}"}

    await client.patch("/v1/me", json={"timezone": "Africa/Lagos"}, headers=lagos_auth)
    await client.patch("/v1/me", json={"timezone": "America/New_York"}, headers=ny_auth)

    due = "2026-08-18T23:30:00Z"
    for auth in (lagos_auth, ny_auth):
        await client.post(
            "/v1/tasks",
            json={"title": "Run 5k", "category": "fitness", "dueAt": due, "allDay": False},
            headers=auth,
        )

    lagos_19 = await client.get("/v1/tasks?date=2026-08-19", headers=lagos_auth)
    ny_18 = await client.get("/v1/tasks?date=2026-08-18", headers=ny_auth)
    lagos_18 = await client.get("/v1/tasks?date=2026-08-18", headers=lagos_auth)

    assert [t["title"] for t in lagos_19.json()["tasks"]] == ["Run 5k"]
    assert [t["title"] for t in ny_18.json()["tasks"]] == ["Run 5k"]
    assert lagos_18.json()["tasks"] == [], "in Lagos that instant is already tomorrow"

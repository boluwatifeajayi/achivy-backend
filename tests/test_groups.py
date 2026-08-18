"""Groups: membership, weekly goals, leaderboard and the members-only feed."""

import pytest


@pytest.fixture
async def theo(client, signup_payload):
    body = (
        await client.post(
            "/v1/auth/signup",
            json=signup_payload(email="theo@hey.com", name="Theo Alvarez", handle="theo"),
        )
    ).json()
    return {"user": body["user"], "auth": {"Authorization": f"Bearer {body['accessToken']}"}}


async def complete_a_task(client, auth, title="Run 5k"):
    task = (
        await client.post("/v1/tasks", json={"title": title, "category": "fitness"}, headers=auth)
    ).json()
    return await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=auth)


async def test_discover_lists_public_groups(client, registered, seeded_groups):
    response = await client.get("/v1/groups?filter=discover", headers=registered["auth"])

    assert response.status_code == 200
    ids = [g["id"] for g in response.json()]
    assert "morning-club" in ids
    assert all(g["joined"] is False for g in response.json())


async def test_group_ids_are_stable_slugs(client, registered, seeded_groups):
    """The client deep-links to these, so they must not be generated uuids."""
    response = await client.get("/v1/groups/morning-club", headers=registered["auth"])

    assert response.status_code == 200
    assert response.json()["id"] == "morning-club"


async def test_icon_is_a_key_not_a_component(client, registered, seeded_groups):
    group = (await client.get("/v1/groups/morning-club", headers=registered["auth"])).json()

    assert group["iconKey"] == "glass"
    assert "groupIcon" not in group


async def test_mine_is_empty_until_you_join(client, registered, seeded_groups):
    before = (await client.get("/v1/groups?filter=mine", headers=registered["auth"])).json()

    await client.post("/v1/groups/morning-club/membership", headers=registered["auth"])
    after = (await client.get("/v1/groups?filter=mine", headers=registered["auth"])).json()

    assert before == []
    assert [g["id"] for g in after] == ["morning-club"]


async def test_join_returns_the_authoritative_count(client, registered, theo, seeded_groups):
    """The client currently increments its own copy and drifts."""
    first = await client.post("/v1/groups/morning-club/membership", headers=registered["auth"])
    second = await client.post("/v1/groups/morning-club/membership", headers=theo["auth"])

    assert first.json() == {"joined": True, "memberCount": 1}
    assert second.json() == {"joined": True, "memberCount": 2}


async def test_joining_twice_does_not_double_count(client, registered, seeded_groups):
    await client.post("/v1/groups/morning-club/membership", headers=registered["auth"])
    again = await client.post("/v1/groups/morning-club/membership", headers=registered["auth"])

    assert again.json()["memberCount"] == 1


async def test_leaving_decrements(client, registered, seeded_groups):
    await client.post("/v1/groups/morning-club/membership", headers=registered["auth"])

    left = await client.delete("/v1/groups/morning-club/membership", headers=registered["auth"])

    assert left.json() == {"joined": False, "memberCount": 0}


async def test_leaving_a_group_you_are_not_in_is_not_an_error(client, registered, seeded_groups):
    response = await client.delete("/v1/groups/morning-club/membership", headers=registered["auth"])

    assert response.status_code == 200
    assert response.json()["memberCount"] == 0


async def test_weekly_goal_counts_member_completions(client, registered, seeded_groups):
    await client.post("/v1/groups/half-marathon/membership", headers=registered["auth"])
    await complete_a_task(client, registered["auth"])
    await complete_a_task(client, registered["auth"], title="Another run")

    group = (await client.get("/v1/groups/half-marathon", headers=registered["auth"])).json()

    assert group["weeklyGoal"]["done"] == 2
    assert group["weeklyGoal"]["target"] == 40
    assert group["weeklyGoal"]["label"] == "training runs"


async def test_a_non_members_work_does_not_count(client, registered, theo, seeded_groups):
    await client.post("/v1/groups/half-marathon/membership", headers=registered["auth"])
    await complete_a_task(client, theo["auth"])

    group = (await client.get("/v1/groups/half-marathon", headers=registered["auth"])).json()

    assert group["weeklyGoal"]["done"] == 0


async def test_leaderboard_ranks_members_by_weekly_xp(client, registered, theo, seeded_groups):
    for auth in (registered["auth"], theo["auth"]):
        await client.post("/v1/groups/half-marathon/membership", headers=auth)
    await complete_a_task(client, theo["auth"], title="one")
    await complete_a_task(client, theo["auth"], title="two")
    await complete_a_task(client, registered["auth"], title="one")

    group = (await client.get("/v1/groups/half-marathon", headers=registered["auth"])).json()

    board = group["leaderboard"]
    assert [e["rank"] for e in board] == [1, 2]
    assert board[0]["user"]["handle"] == "theo"
    assert board[0]["xp"] > board[1]["xp"]
    # The client marks its own row by matching ids; the server sends no isYou.
    assert "isYou" not in board[0]


async def test_member_preview_and_full_list(client, registered, theo, seeded_groups):
    for auth in (registered["auth"], theo["auth"]):
        await client.post("/v1/groups/morning-club/membership", headers=auth)

    group = (await client.get("/v1/groups/morning-club", headers=registered["auth"])).json()
    members = (
        await client.get("/v1/groups/morning-club/members", headers=registered["auth"])
    ).json()

    assert len(group["members"]) == 2
    assert {m["handle"] for m in members} == {"mayao", "theo"}


async def test_group_feed_is_members_only(client, registered, theo, seeded_groups):
    await client.post("/v1/groups/morning-club/membership", headers=theo["auth"])
    await complete_a_task(client, theo["auth"], title="Theo run")

    refused = await client.get("/v1/groups/morning-club/feed", headers=registered["auth"])
    await client.post("/v1/groups/morning-club/membership", headers=registered["auth"])
    allowed = await client.get("/v1/groups/morning-club/feed", headers=registered["auth"])

    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "forbidden"
    assert len(allowed.json()["data"]) == 1


async def test_group_feed_shows_members_without_following_them(
    client, registered, theo, seeded_groups
):
    """Group membership is its own relationship: no follow required."""
    for auth in (registered["auth"], theo["auth"]):
        await client.post("/v1/groups/morning-club/membership", headers=auth)
    await complete_a_task(client, theo["auth"], title="Theo run")

    friends = (await client.get("/v1/feed?scope=friends", headers=registered["auth"])).json()
    group = (await client.get("/v1/groups/morning-club/feed", headers=registered["auth"])).json()

    assert friends["data"] == [], "not following Theo"
    assert len(group["data"]) == 1


async def test_groups_scope_now_returns_group_posts(client, registered, theo, seeded_groups):
    """Phase 7 left this deliberately empty; it is wired up now."""
    for auth in (registered["auth"], theo["auth"]):
        await client.post("/v1/groups/morning-club/membership", headers=auth)
    await complete_a_task(client, theo["auth"], title="Theo run")

    page = (await client.get("/v1/feed?scope=groups", headers=registered["auth"])).json()

    assert [i["post"]["author"]["handle"] for i in page["data"]] == ["theo"]


async def test_a_blocked_member_stays_hidden_in_the_group_feed(
    client, registered, theo, seeded_groups
):
    for auth in (registered["auth"], theo["auth"]):
        await client.post("/v1/groups/morning-club/membership", headers=auth)
    await complete_a_task(client, theo["auth"], title="Theo run")
    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    page = (await client.get("/v1/groups/morning-club/feed", headers=registered["auth"])).json()

    assert page["data"] == [], "a block outranks shared membership"


async def test_unknown_group_is_404(client, registered):
    assert (await client.get("/v1/groups/nope", headers=registered["auth"])).status_code == 404

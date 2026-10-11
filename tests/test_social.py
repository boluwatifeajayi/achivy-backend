"""The follow graph, blocks, search, contact matching and nudges."""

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


@pytest.fixture
async def rosa(client, signup_payload):
    body = (
        await client.post(
            "/v1/auth/signup",
            json=signup_payload(email="rosa@hey.com", name="Rosa Lima", handle="rosa"),
        )
    ).json()
    return {"user": body["user"], "auth": {"Authorization": f"Bearer {body['accessToken']}"}}


async def test_follow_and_unfollow(client, registered, theo):
    followed = await client.post(
        f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"]
    )
    assert followed.json() == {"following": True, "status": "following", "followerCount": 1}

    unfollowed = await client.delete(
        f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"]
    )
    assert unfollowed.json()["followerCount"] == 0


async def test_following_twice_is_not_an_error(client, registered, theo):
    for _ in range(2):
        response = await client.post(
            f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"]
        )
        assert response.status_code == 200
    assert response.json()["followerCount"] == 1


async def test_cannot_follow_yourself(client, registered):
    response = await client.post(
        f"/v1/users/{registered['user']['id']}/follow", headers=registered["auth"]
    )
    assert response.status_code == 400


async def test_a_private_account_gets_a_request_not_a_follower(client, registered, theo):
    await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=theo["auth"]
    )

    response = await client.post(
        f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"]
    )

    body = response.json()
    assert body["status"] == "requested"
    assert body["following"] is False
    assert body["followerCount"] == 0


async def test_a_request_can_be_approved(client, registered, theo):
    """The contract returns "requested" and then offers no way to approve it."""
    await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=theo["auth"]
    )
    await client.post(f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"])

    pending = await client.get("/v1/users/requests", headers=theo["auth"])
    assert [r["user"]["handle"] for r in pending.json()] == ["mayao"]

    approved = await client.post(
        f"/v1/users/{registered['user']['id']}/follow/respond?accept=true", headers=theo["auth"]
    )
    assert approved.json()["followerCount"] == 1

    profile = await client.get(f"/v1/users/{theo['user']['id']}", headers=registered["auth"])
    assert profile.json()["user"]["following"] is True


async def test_a_declined_request_does_not_follow(client, registered, theo):
    await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=theo["auth"]
    )
    await client.post(f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"])

    await client.post(
        f"/v1/users/{registered['user']['id']}/follow/respond?accept=false", headers=theo["auth"]
    )

    profile = await client.get(f"/v1/users/{theo['user']['id']}", headers=registered["auth"])
    assert "following" not in profile.json()["user"] or profile.json()["user"]["following"] is False


async def test_profile_shows_relationship_context(client, registered, theo):
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    profile = (
        await client.get(f"/v1/users/{theo['user']['id']}", headers=registered["auth"])
    ).json()

    assert profile["user"]["followsYou"] is True
    assert profile["user"]["following"] is False
    assert profile["streakAtRisk"] is False


async def test_search_finds_by_name_or_handle(client, registered, theo, rosa):
    by_handle = (await client.get("/v1/users?q=theo", headers=registered["auth"])).json()
    by_name = (await client.get("/v1/users?q=rosa%20l", headers=registered["auth"])).json()

    assert [u["handle"] for u in by_handle] == ["theo"]
    assert [u["handle"] for u in by_name] == ["rosa"]


async def test_search_never_returns_yourself(client, registered, theo):
    found = (await client.get("/v1/users?q=maya", headers=registered["auth"])).json()

    assert registered["user"]["id"] not in [u["id"] for u in found]


async def test_blocking_is_mutual_invisibility(client, registered, theo):
    """Both directions: feeds, search and profiles."""
    await client.post(f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    assert (await client.get("/v1/users?q=theo", headers=registered["auth"])).json() == []
    assert (await client.get("/v1/users?q=maya", headers=theo["auth"])).json() == []
    # 404, not 403: "you are blocked" is itself information.
    assert (
        await client.get(f"/v1/users/{theo['user']['id']}", headers=registered["auth"])
    ).status_code == 404
    assert (
        await client.get(f"/v1/users/{registered['user']['id']}", headers=theo["auth"])
    ).status_code == 404


async def test_blocking_severs_follows_both_ways(client, registered, theo):
    await client.post(f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])
    await client.delete(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    profile = (
        await client.get(f"/v1/users/{theo['user']['id']}", headers=registered["auth"])
    ).json()
    assert profile["user"]["following"] is False, "unblocking does not restore the follow"
    assert profile["user"]["followsYou"] is False


async def test_a_blocked_user_cannot_follow_you(client, registered, theo):
    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    response = await client.post(
        f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"]
    )

    assert response.status_code == 404


async def test_nudging_is_limited_to_once_a_day(client, registered, theo):
    first = await client.post(
        f"/v1/users/{theo['user']['id']}/nudge",
        json={"tone": "kind", "note": "the bar misses you"},
        headers=registered["auth"],
    )
    second = await client.post(
        f"/v1/users/{theo['user']['id']}/nudge", json={"tone": "kind"}, headers=registered["auth"]
    )

    assert first.status_code == 200
    assert second.status_code == 429


async def test_nudges_can_be_turned_off(client, registered, theo):
    await client.patch(
        "/v1/me/settings", json={"privacy": {"friendsCanNudge": False}}, headers=theo["auth"]
    )

    response = await client.post(
        f"/v1/users/{theo['user']['id']}/nudge", json={"tone": "kind"}, headers=registered["auth"]
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "nudges_disabled"


async def test_join_nudge_creates_a_task_on_both_lists(client, registered, theo):
    """One row per person: completing yours does not complete theirs."""
    response = await client.post(
        f"/v1/users/{theo['user']['id']}/nudge", json={"tone": "join"}, headers=registered["auth"]
    )

    assert response.json()["task"] is not None

    from datetime import date, timedelta

    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    mine = (await client.get(f"/v1/tasks?date={tomorrow}", headers=registered["auth"])).json()
    theirs = (await client.get(f"/v1/tasks?date={tomorrow}", headers=theo["auth"])).json()

    assert len(mine["tasks"]) == 1
    assert len(theirs["tasks"]) == 1
    assert mine["tasks"][0]["sharedWith"]["handle"] == "theo"
    assert theirs["tasks"][0]["sharedWith"]["handle"] == "mayao"


async def test_completing_a_shared_task_leaves_the_other_alone(client, registered, theo):
    await client.post(
        f"/v1/users/{theo['user']['id']}/nudge", json={"tone": "join"}, headers=registered["auth"]
    )
    from datetime import date, timedelta

    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    mine = (await client.get(f"/v1/tasks?date={tomorrow}", headers=registered["auth"])).json()

    await client.post(
        f"/v1/tasks/{mine['tasks'][0]['id']}/complete", json={}, headers=registered["auth"]
    )

    theirs = (await client.get(f"/v1/tasks?date={tomorrow}", headers=theo["auth"])).json()
    assert theirs["tasks"][0]["completed"] is False


async def test_contact_match_finds_people_by_email_hash(client, registered, theo):
    from app.modules.social.service import hash_identifier

    response = await client.post(
        "/v1/contacts/match",
        json={"emailHashes": [hash_identifier("theo@hey.com")], "phoneHashes": []},
        headers=registered["auth"],
    )

    assert [u["handle"] for u in response.json()] == ["theo"]


async def test_contact_match_respects_phone_discoverability(client, registered, theo):
    """Being in someone's contacts is not consent to be found by phone."""
    from app.modules.social.service import hash_identifier

    await client.patch("/v1/me", json={"phoneNumber": "+447700900123"}, headers=theo["auth"])
    payload = {"phoneHashes": [hash_identifier("+447700900123")], "emailHashes": []}

    hidden = await client.post("/v1/contacts/match", json=payload, headers=registered["auth"])
    assert hidden.json() == []

    await client.patch(
        "/v1/me/settings", json={"privacy": {"discoverableByPhone": True}}, headers=theo["auth"]
    )
    found = await client.post("/v1/contacts/match", json=payload, headers=registered["auth"])
    assert [u["handle"] for u in found.json()] == ["theo"]


async def test_contact_match_ignores_unknown_hashes(client, registered):
    response = await client.post(
        "/v1/contacts/match",
        json={"emailHashes": ["sha256:nothing"], "phoneHashes": []},
        headers=registered["auth"],
    )

    assert response.json() == []


async def test_climbs_friends_filter_uses_the_follow_graph(client, registered, theo):
    await client.post(
        "/v1/climbs",
        json={"title": "12 books", "category": "education", "target": 12, "unit": "books"},
        headers=theo["auth"],
    )

    before = (await client.get("/v1/climbs?filter=friends", headers=registered["auth"])).json()
    await client.post(f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"])
    after = (await client.get("/v1/climbs?filter=friends", headers=registered["auth"])).json()

    assert before == []
    assert [c["title"] for c in after] == ["12 books"]


async def test_blocked_list_shows_only_who_you_blocked(client, registered, theo):
    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    mine = (await client.get("/v1/users/blocked", headers=registered["auth"])).json()
    theirs = (await client.get("/v1/users/blocked", headers=theo["auth"])).json()

    assert [u["id"] for u in mine] == [theo["user"]["id"]]
    assert theirs == [], "the blocked person must never learn they were blocked"


async def test_unblocking_removes_them_from_the_blocked_list(client, registered, theo):
    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])
    await client.delete(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    assert (await client.get("/v1/users/blocked", headers=registered["auth"])).json() == []


async def test_reporting_a_user(client, registered, theo):
    response = await client.post(
        f"/v1/users/{theo['user']['id']}/report",
        json={"reason": "Harassment"},
        headers=registered["auth"],
    )

    assert response.status_code == 204


async def test_you_cannot_report_yourself_or_a_stranger_id(client, registered):
    own = await client.post(
        f"/v1/users/{registered['user']['id']}/report",
        json={"reason": "x"},
        headers=registered["auth"],
    )
    ghost = await client.post(
        "/v1/users/not-a-user/report", json={"reason": "x"}, headers=registered["auth"]
    )

    assert own.status_code == 400
    assert ghost.status_code == 404

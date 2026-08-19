"""GET /users/suggested — who to follow when the feed is empty.

Added without tests; these are them.
"""

import pytest


@pytest.fixture
async def others(client, signup_payload):
    made = []
    for i in range(4):
        body = (
            await client.post(
                "/v1/auth/signup",
                json=signup_payload(email=f"p{i}@hey.com", handle=f"person{i}", name=f"Person {i}"),
            )
        ).json()
        made.append(
            {"user": body["user"], "auth": {"Authorization": f"Bearer {body['accessToken']}"}}
        )
    return made


async def suggested(client, auth, query=""):
    response = await client.get(f"/v1/users/suggested{query}", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


async def test_it_suggests_people_without_a_search_query(client, registered, others):
    """The whole point: /users?q= needs something typed, this does not."""
    found = await suggested(client, registered["auth"])

    handles = {u["handle"] for u in found}
    assert handles == {"person0", "person1", "person2", "person3"}


async def test_it_never_suggests_you_to_yourself(client, registered, others):
    found = await suggested(client, registered["auth"])

    assert registered["user"]["id"] not in {u["id"] for u in found}


async def test_people_you_already_follow_drop_out(client, registered, others):
    await client.post(f"/v1/users/{others[0]['user']['id']}/follow", headers=registered["auth"])

    found = await suggested(client, registered["auth"])

    assert "person0" not in {u["handle"] for u in found}
    assert len(found) == 3


async def test_blocked_people_are_invisible_in_both_directions(client, registered, others):
    await client.post(f"/v1/users/{others[0]['user']['id']}/block", headers=registered["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/block", headers=others[1]["auth"])

    mine = await suggested(client, registered["auth"])

    handles = {u["handle"] for u in mine}
    assert "person0" not in handles, "someone you blocked"
    assert "person1" not in handles, "someone who blocked you"


async def test_the_limit_is_honoured_and_bounded(client, registered, others):
    assert len(await suggested(client, registered["auth"], "?limit=2")) == 2

    too_many = await client.get("/v1/users/suggested?limit=500", headers=registered["auth"])
    assert too_many.status_code == 400


async def test_the_limit_still_fills_after_exclusions(client, registered, others):
    """Excluded people must not eat into the page: asking for 2 should return
    2 suggestions, not 2 minus whoever was filtered out."""
    await client.post(f"/v1/users/{others[0]['user']['id']}/follow", headers=registered["auth"])
    await client.post(f"/v1/users/{others[1]['user']['id']}/block", headers=registered["auth"])

    found = await suggested(client, registered["auth"], "?limit=2")

    assert len(found) == 2


async def test_a_deleted_account_is_not_suggested(client, registered, others):
    await client.delete("/v1/account", headers=others[0]["auth"])

    found = await suggested(client, registered["auth"])

    assert "person0" not in {u["handle"] for u in found}


async def test_it_returns_the_public_user_shape(client, registered, others):
    found = await suggested(client, registered["auth"])

    person = found[0]
    assert {"id", "name", "handle"} <= set(person)
    assert "email" not in person, "email is not part of the public User shape"


async def test_nobody_to_suggest_is_an_empty_list(client, registered):
    assert await suggested(client, registered["auth"]) == []


async def test_it_needs_a_token(client):
    assert (await client.get("/v1/users/suggested")).status_code == 401


async def test_suggested_is_not_read_as_a_user_id(client, registered, others):
    """/users/{user_id} would happily match "suggested" if it were registered
    first. Route order decides this and moving a function breaks it."""
    response = await client.get("/v1/users/suggested", headers=registered["auth"])

    assert response.status_code == 200
    assert isinstance(response.json(), list)


async def test_someone_you_have_already_requested_is_not_suggested_again(
    client, registered, others
):
    """A pending request is already a decision. Suggesting them again shows a
    Follow button that does nothing new."""
    await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=others[0]["auth"]
    )
    response = await client.post(
        f"/v1/users/{others[0]['user']['id']}/follow", headers=registered["auth"]
    )
    assert response.json()["status"] == "requested"

    found = await suggested(client, registered["auth"])

    assert "person0" not in {u["handle"] for u in found}


async def test_a_declined_request_makes_them_suggestable_again(client, registered, others):
    """Declined is not pending: they can come back around."""
    await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=others[0]["auth"]
    )
    await client.post(f"/v1/users/{others[0]['user']['id']}/follow", headers=registered["auth"])
    await client.post(
        f"/v1/users/{registered['user']['id']}/follow/respond?accept=false",
        headers=others[0]["auth"],
    )

    found = await suggested(client, registered["auth"])

    assert "person0" in {u["handle"] for u in found}

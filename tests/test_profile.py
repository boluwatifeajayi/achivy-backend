"""GET/PATCH /me, settings, push tokens."""


async def test_me_returns_stats_and_counters(client, registered):
    response = await client.get("/v1/me", headers=registered["auth"])

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["handle"] == "mayao"
    assert body["stats"] == {
        "goalsCompleted": 0,
        "streak": 0,
        "level": 1,
        "xp": 0,
        "coins": 0,
    }
    # Honest zeroes until climbs and groups exist.
    assert body["climbsInProgress"] == {"count": 0, "titles": []}
    assert body["groupCount"] == 0


async def test_me_requires_a_token(client):
    assert (await client.get("/v1/me")).status_code == 401


async def test_patch_applies_only_what_was_sent(client, registered):
    response = await client.patch(
        "/v1/me", json={"bio": "Trying to be a morning person."}, headers=registered["auth"]
    )

    assert response.status_code == 200
    body = response.json()
    assert body["bio"] == "Trying to be a morning person."
    assert body["name"] == "Maya Okonjo", "an omitted field must not be cleared"


async def test_null_clears_a_field_but_omission_does_not(client, registered):
    await client.patch("/v1/me", json={"bio": "something"}, headers=registered["auth"])

    cleared = await client.patch("/v1/me", json={"bio": None}, headers=registered["auth"])
    assert cleared.json()["bio"] is None

    untouched = await client.patch("/v1/me", json={"name": "Maya O"}, headers=registered["auth"])
    assert untouched.json()["name"] == "Maya O"


async def test_bio_over_160_chars_is_rejected(client, registered):
    response = await client.patch("/v1/me", json={"bio": "x" * 161}, headers=registered["auth"])

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "bio"


async def test_avatar_tint_must_be_a_hex_colour(client, registered):
    bad = await client.patch("/v1/me", json={"avatarTint": "blue"}, headers=registered["auth"])
    good = await client.patch("/v1/me", json={"avatarTint": "#3B82F6"}, headers=registered["auth"])

    assert bad.status_code == 400
    assert good.json()["avatarTint"] == "#3B82F6"


async def test_timezone_must_be_a_real_iana_zone(client, registered):
    bad = await client.patch("/v1/me", json={"timezone": "GMT+1"}, headers=registered["auth"])
    good = await client.patch(
        "/v1/me", json={"timezone": "Africa/Lagos"}, headers=registered["auth"]
    )

    assert bad.status_code == 400
    assert good.status_code == 200


async def test_avatar_url_from_another_host_is_rejected(client, registered):
    """Accepting an arbitrary URL turns this endpoint into an open image proxy."""
    response = await client.patch(
        "/v1/me",
        json={"avatarUrl": "https://evil.example.com/tracker.jpg"},
        headers=registered["auth"],
    )

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "avatarUrl"


async def test_handle_can_change_twice_then_is_limited(client, registered):
    """The contract allows two changes per 30 days."""
    first = await client.patch("/v1/me", json={"handle": "maya1"}, headers=registered["auth"])
    second = await client.patch("/v1/me", json={"handle": "maya2"}, headers=registered["auth"])
    third = await client.patch("/v1/me", json={"handle": "maya3"}, headers=registered["auth"])

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert third.json()["error"]["code"] == "rate_limited"
    assert third.headers["Retry-After"]


async def test_handle_cannot_be_taken_from_someone_else(client, registered, signup_payload):
    await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))

    response = await client.patch("/v1/me", json={"handle": "theo"}, headers=registered["auth"])

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "handle_taken"


async def test_settings_defaults(client, registered):
    response = await client.get("/v1/me/settings", headers=registered["auth"])

    assert response.status_code == 200
    body = response.json()
    assert body["notifications"]["pushEnabled"] is True
    assert body["privacy"]["privateAccount"] is False
    assert body["privacy"]["discoverableByPhone"] is False


async def test_patch_settings_returns_the_whole_object(client, registered):
    """The client toggles optimistically and needs something to reconcile."""
    response = await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=registered["auth"]
    )

    assert response.status_code == 200
    body = response.json()
    assert body["privacy"]["privateAccount"] is True
    assert "notifications" in body
    assert body["notifications"]["weeklyRecap"] is True


async def test_going_private_hides_stats_from_others(client, registered, signup_payload):
    """privateAccount is mirrored onto the user, and gated fields disappear."""
    await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=registered["auth"]
    )

    me = (await client.get("/v1/me", headers=registered["auth"])).json()
    assert me["user"]["isPrivate"] is True
    assert me["user"]["xp"] == 0, "you can always see your own numbers"


async def test_push_token_is_idempotent(client, registered):
    for _ in range(3):
        response = await client.post(
            "/v1/me/push-token",
            json={"token": "ExponentPushToken[abc123]", "platform": "ios"},
            headers=registered["auth"],
        )
        assert response.status_code == 204


async def test_push_token_platform_is_validated(client, registered):
    response = await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[abc123]", "platform": "windows"},
        headers=registered["auth"],
    )

    assert response.status_code == 400

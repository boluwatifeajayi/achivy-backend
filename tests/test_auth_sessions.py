"""Login, refresh rotation, reuse detection, logout."""


async def test_login_returns_a_session(client, registered):
    response = await client.post(
        "/v1/auth/login", json={"email": registered["email"], "password": registered["password"]}
    )

    assert response.status_code == 200
    assert response.json()["user"]["handle"] == "mayao"


async def test_wrong_password_and_unknown_email_are_indistinguishable(client, registered):
    """Anything that separates these two turns the login form into a
    membership oracle: 'is this person on Achivy?'"""
    wrong_password = await client.post(
        "/v1/auth/login", json={"email": registered["email"], "password": "nope-nope-nope"}
    )
    unknown_email = await client.post(
        "/v1/auth/login", json={"email": "ghost@hey.com", "password": "nope-nope-nope"}
    )

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert wrong_password.json()["error"]["code"] == "invalid_credentials"


async def test_refresh_rotates_the_token(client, registered):
    response = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})

    assert response.status_code == 200
    rotated = response.json()["refreshToken"]
    assert rotated != registered["refresh"]

    # The new one works...
    assert (
        await client.post("/v1/auth/refresh", json={"refreshToken": rotated})
    ).status_code == 200


async def test_a_retry_after_a_lost_rotation_keeps_the_session(client, registered):
    """The response to a rotation does not always reach the phone.

    A dropped connection, a failed write to secure storage, the app being
    killed — and the client comes back later with the last token it managed to
    keep, which the server has already spent. Nobody ever used the replacement,
    so nobody else can be holding it, and logging that person out protects
    nothing while costing them their session. This happened twice in
    production before it was handled: tokens twelve minutes and four hours
    stale, replacements never used.
    """
    first = (
        await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})
    ).json()

    # The client never received `first`, so it retries with what it still has.
    retry = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})

    assert retry.status_code == 200
    recovered = retry.json()["refreshToken"]
    assert recovered != first["refreshToken"]

    # The session continues on the recovered token.
    again = await client.post("/v1/auth/refresh", json={"refreshToken": recovered})
    assert again.status_code == 200


async def test_the_orphaned_replacement_is_retired(client, registered):
    """Recovery must not leave two live tokens behind: the one nobody received
    is revoked as part of handing out its successor."""
    orphan = (
        await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})
    ).json()["refreshToken"]
    await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})

    response = await client.post("/v1/auth/refresh", json={"refreshToken": orphan})

    assert response.status_code == 401


async def test_reuse_after_the_replacement_was_used_kills_the_family(client, registered):
    """The theft case, and the reason the rule is about use rather than time.

    Once the replacement has been used, two parties hold tokens from this
    family. Which one is the thief is unknowable, so neither keeps the session.
    """
    second = (
        await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})
    ).json()["refreshToken"]
    third = (await client.post("/v1/auth/refresh", json={"refreshToken": second})).json()[
        "refreshToken"
    ]

    # The original comes back after the chain has moved on twice.
    replay = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})

    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "token_invalid"
    # And the whole family dies with it: victim and thief are indistinguishable.
    assert (await client.post("/v1/auth/refresh", json={"refreshToken": third})).status_code == 401


async def test_unknown_refresh_token_is_rejected(client, registered):
    response = await client.post("/v1/auth/refresh", json={"refreshToken": "rt_made_up"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_invalid"


async def test_logout_revokes_the_token(client, registered):
    response = await client.post(
        "/v1/auth/logout",
        json={"refreshToken": registered["refresh"]},
        headers=registered["auth"],
    )
    assert response.status_code == 204

    after = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})
    assert after.status_code == 401


async def test_logout_twice_is_still_204(client, registered):
    for _ in range(2):
        response = await client.post(
            "/v1/auth/logout",
            json={"refreshToken": registered["refresh"]},
            headers=registered["auth"],
        )
        assert response.status_code == 204


async def test_protected_route_rejects_a_missing_token(client):
    response = await client.post("/v1/account/delete/code")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_invalid"


async def test_protected_route_rejects_a_garbage_token(client):
    response = await client.post(
        "/v1/account/delete/code", headers={"Authorization": "Bearer not-a-jwt"}
    )

    assert response.status_code == 401

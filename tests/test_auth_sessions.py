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


async def test_reusing_a_spent_refresh_token_revokes_the_whole_family(client, registered):
    """The security-critical one.

    A refresh token may be redeemed exactly once. If a spent token comes back,
    the only explanations are a replay or a theft, and we cannot tell which —
    so every token in the family dies and the real user signs in again.
    """
    first = (
        await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})
    ).json()["refreshToken"]

    # The attacker (or a buggy client) replays the original.
    replay = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "token_invalid"

    # ...and the legitimately-rotated token is now dead too. That is the point:
    # we cannot tell victim from thief, so nobody keeps the session.
    after = await client.post("/v1/auth/refresh", json={"refreshToken": first})
    assert after.status_code == 401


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
    response = await client.delete("/v1/account")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_invalid"


async def test_protected_route_rejects_a_garbage_token(client):
    response = await client.delete("/v1/account", headers={"Authorization": "Bearer not-a-jwt"})

    assert response.status_code == 401

"""Password reset. The email goes to the console mailer's outbox."""

import re


def _token_from(outbox) -> str:
    """Pick the reset mail out of the outbox.

    Signing up now also sends a welcome, so "the only message" is no longer a
    safe assumption — find the one this test is about.
    """
    resets = [e for e in outbox if "Reset" in e.subject]
    assert len(resets) == 1, f"expected one reset email, got {[e.subject for e in outbox]}"
    match = re.search(r"token=([\w\-\.]+)", resets[0].text)
    assert match, resets[0].text
    return match.group(1)


async def test_forgot_password_sends_a_link(client, registered, outbox):
    outbox.clear()  # the signup in the fixture already sent a welcome
    response = await client.post("/v1/auth/password/forgot", json={"email": registered["email"]})

    assert response.status_code == 204
    assert len(outbox) == 1
    assert outbox[0].to == registered["email"]
    assert "achivy://reset-password?token=" in outbox[0].text


async def test_forgot_password_is_silent_about_unknown_addresses(client, outbox):
    """204 either way. Anything else leaks who has an account."""
    outbox.clear()
    response = await client.post("/v1/auth/password/forgot", json={"email": "ghost@hey.com"})

    assert response.status_code == 204
    assert outbox == []


async def test_reset_changes_the_password(client, registered, outbox):
    await client.post("/v1/auth/password/forgot", json={"email": registered["email"]})
    token = _token_from(outbox)

    response = await client.post(
        "/v1/auth/password/reset", json={"token": token, "password": "brand-new-password"}
    )
    assert response.status_code == 204

    old = await client.post(
        "/v1/auth/login", json={"email": registered["email"], "password": registered["password"]}
    )
    assert old.status_code == 401

    new = await client.post(
        "/v1/auth/login", json={"email": registered["email"], "password": "brand-new-password"}
    )
    assert new.status_code == 200


async def test_reset_token_works_only_once(client, registered, outbox):
    await client.post("/v1/auth/password/forgot", json={"email": registered["email"]})
    token = _token_from(outbox)

    first = await client.post(
        "/v1/auth/password/reset", json={"token": token, "password": "brand-new-password"}
    )
    second = await client.post(
        "/v1/auth/password/reset", json={"token": token, "password": "another-password"}
    )

    assert first.status_code == 204
    assert second.status_code == 401


async def test_reset_revokes_existing_sessions(client, registered, outbox):
    """If a password is being reset, assume the old sessions are compromised."""
    await client.post("/v1/auth/password/forgot", json={"email": registered["email"]})
    token = _token_from(outbox)

    await client.post(
        "/v1/auth/password/reset", json={"token": token, "password": "brand-new-password"}
    )

    stale = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})
    assert stale.status_code == 401


async def test_reset_rejects_a_weak_password(client, registered, outbox):
    await client.post("/v1/auth/password/forgot", json={"email": registered["email"]})
    token = _token_from(outbox)

    response = await client.post(
        "/v1/auth/password/reset", json={"token": token, "password": "abc"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "password"

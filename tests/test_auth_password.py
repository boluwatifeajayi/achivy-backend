"""Password reset by emailed one-time code. The email goes to the console
mailer's outbox."""

import re

from app.core.config import settings


def _code_from(outbox) -> str:
    """Pick the reset mail out of the outbox.

    Signing up also sends a welcome, so "the only message" is not a safe
    assumption — find the one this test is about.
    """
    resets = [e for e in outbox if "reset code" in e.subject]
    assert resets, f"no reset email in {[e.subject for e in outbox]}"
    match = re.search(r"^(\d{6})$", resets[-1].text, re.MULTILINE)
    assert match, resets[-1].text
    return match.group(1)


async def _ask_for_code(client, outbox, email) -> str:
    await client.post("/v1/auth/password/forgot", json={"email": email})
    return _code_from(outbox)


def _wrong(code: str) -> str:
    return "000000" if code != "000000" else "111111"


async def test_forgot_password_emails_a_code_not_a_link(client, registered, outbox):
    outbox.clear()  # the signup in the fixture already sent a welcome
    response = await client.post("/v1/auth/password/forgot", json={"email": registered["email"]})

    assert response.status_code == 204
    assert len(outbox) == 1
    assert outbox[0].to == registered["email"]
    assert re.search(r"^\d{6}$", outbox[0].text, re.MULTILINE)
    assert "reset-password?token" not in outbox[0].text
    assert "reset-password?token" not in outbox[0].html


async def test_forgot_password_is_silent_about_unknown_addresses(client, outbox):
    """204 either way. Anything else leaks who has an account."""
    outbox.clear()
    response = await client.post("/v1/auth/password/forgot", json={"email": "ghost@hey.com"})

    assert response.status_code == 204
    assert outbox == []


async def test_reset_changes_the_password(client, registered, outbox):
    code = await _ask_for_code(client, outbox, registered["email"])

    response = await client.post(
        "/v1/auth/password/reset",
        json={"email": registered["email"], "code": code, "password": "brand-new-password"},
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


async def test_verify_checks_a_code_without_spending_it(client, registered, outbox):
    code = await _ask_for_code(client, outbox, registered["email"])

    verified = await client.post(
        "/v1/auth/password/verify", json={"email": registered["email"], "code": code}
    )
    assert verified.status_code == 204

    # Still good for the real reset afterwards.
    reset = await client.post(
        "/v1/auth/password/reset",
        json={"email": registered["email"], "code": code, "password": "brand-new-password"},
    )
    assert reset.status_code == 204


async def test_verify_rejects_a_wrong_code(client, registered, outbox):
    code = await _ask_for_code(client, outbox, registered["email"])

    response = await client.post(
        "/v1/auth/password/verify", json={"email": registered["email"], "code": _wrong(code)}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_invalid"


async def test_a_code_works_only_once(client, registered, outbox):
    code = await _ask_for_code(client, outbox, registered["email"])
    body = {"email": registered["email"], "code": code, "password": "brand-new-password"}

    first = await client.post("/v1/auth/password/reset", json=body)
    second = await client.post(
        "/v1/auth/password/reset", json={**body, "password": "another-password"}
    )

    assert first.status_code == 204
    assert second.status_code == 401


async def test_five_wrong_guesses_lock_the_code_even_for_the_right_one(client, registered, outbox):
    """Six digits is only a million values — the attempt cap is the defence."""
    code = await _ask_for_code(client, outbox, registered["email"])
    guess = _wrong(code)

    for _ in range(5):
        wrong = await client.post(
            "/v1/auth/password/verify", json={"email": registered["email"], "code": guess}
        )
        assert wrong.status_code == 401

    right = await client.post(
        "/v1/auth/password/reset",
        json={"email": registered["email"], "code": code, "password": "brand-new-password"},
    )
    assert right.status_code == 401, "a locked code must stay locked"


async def test_asking_again_retires_the_earlier_code(client, registered, outbox):
    first = await _ask_for_code(client, outbox, registered["email"])
    outbox.clear()
    second = await _ask_for_code(client, outbox, registered["email"])

    if first != second:  # a one-in-a-million repeat would make this vacuous
        stale = await client.post(
            "/v1/auth/password/reset",
            json={"email": registered["email"], "code": first, "password": "brand-new-password"},
        )
        assert stale.status_code == 401

    fresh = await client.post(
        "/v1/auth/password/reset",
        json={"email": registered["email"], "code": second, "password": "brand-new-password"},
    )
    assert fresh.status_code == 204


async def test_an_expired_code_is_rejected(client, registered, outbox, monkeypatch):
    # A negative lifetime issues a code that is already past its expiry.
    monkeypatch.setattr(settings, "password_reset_ttl_minutes", -1)
    code = await _ask_for_code(client, outbox, registered["email"])

    response = await client.post(
        "/v1/auth/password/reset",
        json={"email": registered["email"], "code": code, "password": "brand-new-password"},
    )
    assert response.status_code == 401


async def test_a_code_for_one_account_does_not_open_another(
    client, registered, outbox, signup_payload
):
    code = await _ask_for_code(client, outbox, registered["email"])
    await client.post(
        "/v1/auth/signup",
        json=signup_payload(email="other@hey.com", handle="other_user"),
    )

    response = await client.post(
        "/v1/auth/password/reset",
        json={"email": "other@hey.com", "code": code, "password": "brand-new-password"},
    )
    assert response.status_code == 401


async def test_unknown_email_gets_the_same_answer_as_a_wrong_code(client, registered, outbox):
    code = await _ask_for_code(client, outbox, registered["email"])

    ghost = await client.post(
        "/v1/auth/password/verify", json={"email": "ghost@hey.com", "code": code}
    )
    wrong = await client.post(
        "/v1/auth/password/verify", json={"email": registered["email"], "code": _wrong(code)}
    )

    assert ghost.status_code == wrong.status_code == 401
    assert ghost.json() == wrong.json()


async def test_reset_revokes_existing_sessions(client, registered, outbox):
    """If a password is being reset, assume the old sessions are compromised."""
    code = await _ask_for_code(client, outbox, registered["email"])

    await client.post(
        "/v1/auth/password/reset",
        json={"email": registered["email"], "code": code, "password": "brand-new-password"},
    )

    stale = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})
    assert stale.status_code == 401


async def test_reset_rejects_a_weak_password(client, registered, outbox):
    code = await _ask_for_code(client, outbox, registered["email"])

    response = await client.post(
        "/v1/auth/password/reset",
        json={"email": registered["email"], "code": code, "password": "abc"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "password"


async def test_a_malformed_code_is_a_validation_error(client, registered):
    response = await client.post(
        "/v1/auth/password/verify", json={"email": registered["email"], "code": "12ab"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "code"

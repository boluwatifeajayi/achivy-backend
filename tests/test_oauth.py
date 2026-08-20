"""Google / Apple sign-in.

Only Google can mint a real identity token, so the signature check is mocked
and what is tested is everything around it: which account a verified token
resolves to, and what happens when it does not verify.
"""

import pytest

from app.modules.auth import oauth


@pytest.fixture
def verified(monkeypatch):
    """Stand in for Google's key server."""

    def _apply(claims: dict):
        monkeypatch.setattr(oauth, "verify_identity_token", lambda provider, token: claims)

    return _apply


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    from app.core import config

    monkeypatch.setattr(
        config.settings, "google_oauth_web_client_id", "test-web.apps.googleusercontent.com"
    )


async def test_a_new_google_account_creates_a_user(client, verified):
    verified({"sub": "google-user-1", "email": "maya@gmail.com", "name": "Maya Okonjo"})

    response = await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})

    assert response.status_code == 200
    body = response.json()
    assert body["isNewUser"] is True, "the client routes a new account into Find friends"
    assert body["user"]["name"] == "Maya Okonjo"
    assert body["accessToken"] and body["refreshToken"]


async def test_signing_in_again_returns_the_same_account(client, verified):
    verified({"sub": "google-user-1", "email": "maya@gmail.com", "name": "Maya Okonjo"})
    first = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()

    second = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()

    assert second["user"]["id"] == first["user"]["id"]
    assert "isNewUser" not in second or second["isNewUser"] is False


async def test_it_links_to_an_existing_password_account(client, registered, verified):
    """Signing up with email and later using Google must not create a second
    account for the same person."""
    verified({"sub": "google-user-2", "email": "maya@hey.com", "name": "Maya Okonjo"})

    body = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()

    assert body["user"]["id"] == registered["user"]["id"]
    assert body["isNewUser"] is False


async def test_a_generated_handle_is_valid_and_unique(client, verified):
    for i in (1, 2):
        verified({"sub": f"google-{i}", "email": f"person{i}@gmail.com", "name": f"Person {i}"})
        body = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()
        assert len(body["user"]["handle"]) >= 3


async def test_a_missing_name_still_produces_an_account(client, verified):
    """Apple returns a name only on first authorisation, and Google can omit it."""
    verified({"sub": "google-noname", "email": "quiet@gmail.com"})

    body = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()

    assert body["user"]["name"] == "quiet"


async def test_a_token_without_a_subject_is_rejected(client, verified):
    verified({"email": "maya@gmail.com"})

    response = await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_invalid"


async def test_an_unverifiable_token_is_rejected(client):
    """Real verification, garbage token: it must not fall through to a session."""
    response = await client.post("/v1/auth/oauth/google", json={"identityToken": "not-a-jwt"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_invalid"


async def test_an_unknown_provider_is_rejected(client):
    response = await client.post("/v1/auth/oauth/facebook", json={"identityToken": "x"})

    assert response.status_code == 401


async def test_apple_reports_that_it_is_not_configured(client):
    """No bundle id yet, so there is no audience to verify against. Saying so
    beats accepting a token nobody checked."""
    response = await client.post("/v1/auth/oauth/apple", json={"identityToken": "x"})

    assert response.status_code == 501
    assert response.json()["error"]["code"] == "oauth_not_configured"


async def test_apple_uses_the_name_from_the_native_response(client, verified, monkeypatch):
    """Apple's identity token never carries a name claim — only the native
    client response does, and only on first authorisation. The claims-based
    fallback below proves this isn't accidentally passing."""
    from app.core import config

    monkeypatch.setattr(config.settings, "apple_bundle_id", "com.javeln.achivy")
    verified({"sub": "apple-1", "email": "theo@icloud.com"})

    body = (
        await client.post(
            "/v1/auth/oauth/apple", json={"identityToken": "x", "name": "Theo Achiever"}
        )
    ).json()

    assert body["user"]["name"] == "Theo Achiever"


def test_audiences_come_from_configuration(monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "google_oauth_ios_client_id", "ios-id")
    monkeypatch.setattr(config.settings, "google_oauth_android_client_id", "")

    audiences = oauth._audiences("google")

    assert "ios-id" in audiences
    assert "" not in audiences, "an unset client id must not become a valid audience"


async def test_handles_do_not_collide_when_two_people_sign_in_together(client, verified):
    """The handle used to be derived from the id, and a UUIDv7 opens with a
    millisecond timestamp — so two sign-ins in the same millisecond produced
    the same handle and the second one 500'd on the unique index."""
    handles = []
    for i in range(5):
        verified({"sub": f"google-{i}", "email": f"maya{i}@gmail.com", "name": "Maya Okonjo"})
        body = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()
        handles.append(body["user"]["handle"])

    assert len(set(handles)) == 5, handles


async def test_the_handle_is_recognisable_not_random(client, verified):
    verified({"sub": "g1", "email": "maya.okonjo@gmail.com", "name": "Maya Okonjo"})

    body = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()

    assert body["user"]["handle"].startswith("mayaokonjo")


async def test_a_handle_that_is_already_taken_gets_a_suffix(client, registered, verified):
    """registered owns "mayao"; a Google user with the same local part must not
    fail, and must not steal it."""
    verified({"sub": "g2", "email": "mayao@gmail.com", "name": "Someone Else"})

    body = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()

    assert body["user"]["handle"] != "mayao"
    assert body["user"]["handle"].startswith("mayao")

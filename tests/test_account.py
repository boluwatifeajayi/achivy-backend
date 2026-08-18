"""Account deletion: soft now, hard after the grace window."""

from datetime import datetime


async def test_delete_account_returns_a_purge_date(client, registered):
    response = await client.delete("/v1/account", headers=registered["auth"])

    assert response.status_code == 202
    purge_at = datetime.fromisoformat(response.json()["purgeAt"])
    assert 29 <= (purge_at - datetime.now(purge_at.tzinfo)).days <= 30


async def test_deleted_account_cannot_log_in(client, registered):
    await client.delete("/v1/account", headers=registered["auth"])

    response = await client.post(
        "/v1/auth/login", json={"email": registered["email"], "password": registered["password"]}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_deleting_revokes_existing_sessions(client, registered):
    await client.delete("/v1/account", headers=registered["auth"])

    response = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})

    assert response.status_code == 401


async def test_access_token_stops_working_after_deletion(client, registered):
    """The JWT is still cryptographically valid for up to 15 minutes, so the
    user lookup is what has to reject it."""
    await client.delete("/v1/account", headers=registered["auth"])

    response = await client.delete("/v1/account", headers=registered["auth"])

    assert response.status_code == 401

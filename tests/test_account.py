"""Account deletion: confirmed by an emailed code, then immediate and permanent."""

import re


def _code_from(outbox) -> str:
    mails = [e for e in outbox if "Confirm deleting" in e.subject]
    assert mails, f"no deletion code email in {[e.subject for e in outbox]}"
    match = re.search(r"^(\d{6})$", mails[-1].text, re.MULTILINE)
    assert match, mails[-1].text
    return match.group(1)


async def _delete_with_code(client, registered, outbox, code=None):
    """Asks for a code and spends it (or a supplied wrong one)."""
    asked = await client.post("/v1/account/delete/code", headers=registered["auth"])
    assert asked.status_code == 204
    return await client.post(
        "/v1/account/delete",
        json={"code": code or _code_from(outbox)},
        headers=registered["auth"],
    )


async def test_delete_account_is_immediate_and_permanent(client, registered, outbox, session):
    from app.modules.users.models import User

    response = await _delete_with_code(client, registered, outbox)

    assert response.status_code == 204
    assert await session.get(User, registered["user"]["id"]) is None, "the row itself is gone"


async def test_the_email_and_handle_can_be_used_again_straight_away(
    client, registered, outbox, signup_payload
):
    await _delete_with_code(client, registered, outbox)

    again = await client.post("/v1/auth/signup", json=signup_payload())

    assert again.status_code == 201, again.text


async def test_deleting_takes_everything_with_it(
    client, registered, outbox, session, signup_payload
):
    """A real account has rows in many tables — a missing cascade would turn
    this into a 500 and leave the account half-deleted."""
    from sqlalchemy import select

    from app.modules.feed.models import Post
    from app.modules.messages.models import Message
    from app.modules.social.models import Block, Follow

    other = (
        await client.post(
            "/v1/auth/signup",
            json=signup_payload(email="friend@hey.com", name="Friend", handle="friendly"),
        )
    ).json()
    other_auth = {"Authorization": f"Bearer {other['accessToken']}"}
    mine, theirs = registered["user"]["id"], other["user"]["id"]

    await client.post(f"/v1/users/{theirs}/follow", headers=registered["auth"])
    await client.post(f"/v1/users/{mine}/follow", headers=other_auth)
    task = (
        await client.post(
            "/v1/tasks", json={"title": "Run", "category": "fitness"}, headers=registered["auth"]
        )
    ).json()
    await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"])
    thread = (
        await client.post("/v1/conversations", json={"userId": theirs}, headers=registered["auth"])
    ).json()
    await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "hi"},
        headers=registered["auth"],
    )
    await client.post(f"/v1/users/{theirs}/block", headers=registered["auth"])
    await client.post(
        f"/v1/users/{theirs}/report", json={"reason": "x"}, headers=registered["auth"]
    )

    response = await _delete_with_code(client, registered, outbox)

    assert response.status_code == 204
    for model, column in (
        (Post, Post.author_id),
        (Message, Message.sender_id),
        (Follow, Follow.follower_id),
        (Block, Block.blocker_id),
    ):
        leftovers = (await session.execute(select(model).where(column == mine))).scalars().all()
        assert leftovers == [], model.__name__
    # The other person is untouched.
    assert (await client.get("/v1/me", headers=other_auth)).status_code == 200


async def test_the_code_goes_to_the_account_email(client, registered, outbox):
    outbox.clear()
    await client.post("/v1/account/delete/code", headers=registered["auth"])

    assert len(outbox) == 1
    assert outbox[0].to == registered["email"]


async def test_deleting_needs_a_code(client, registered):
    response = await client.post("/v1/account/delete", json={}, headers=registered["auth"])

    assert response.status_code == 400


async def test_a_wrong_code_does_not_delete(client, registered, outbox):
    await client.post("/v1/account/delete/code", headers=registered["auth"])
    code = _code_from(outbox)
    wrong = "000000" if code != "000000" else "111111"

    response = await client.post(
        "/v1/account/delete", json={"code": wrong}, headers=registered["auth"]
    )
    assert response.status_code == 401

    still_there = await client.post(
        "/v1/auth/login", json={"email": registered["email"], "password": registered["password"]}
    )
    assert still_there.status_code == 200


async def test_five_wrong_codes_lock_deletion_until_a_new_one_is_asked_for(
    client, registered, outbox
):
    await client.post("/v1/account/delete/code", headers=registered["auth"])
    code = _code_from(outbox)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        await client.post("/v1/account/delete", json={"code": wrong}, headers=registered["auth"])

    locked = await client.post(
        "/v1/account/delete", json={"code": code}, headers=registered["auth"]
    )

    assert locked.status_code == 401, "a locked code must stay locked"


async def test_a_password_reset_code_cannot_delete_the_account(client, registered, outbox):
    """Same table, different purpose — one must never unlock the other."""
    await client.post("/v1/auth/password/forgot", json={"email": registered["email"]})
    resets = [e for e in outbox if "reset code" in e.subject]
    code = re.search(r"^(\d{6})$", resets[-1].text, re.MULTILINE).group(1)

    response = await client.post(
        "/v1/account/delete", json={"code": code}, headers=registered["auth"]
    )

    assert response.status_code == 401


async def test_deletion_needs_a_signed_in_user(client):
    assert (await client.post("/v1/account/delete/code")).status_code == 401
    assert (await client.post("/v1/account/delete", json={"code": "123456"})).status_code == 401


async def test_the_old_unconfirmed_delete_route_is_gone(client, registered):
    response = await client.delete("/v1/account", headers=registered["auth"])

    assert response.status_code in (404, 405)


async def test_deleted_account_cannot_log_in(client, registered, outbox):
    await _delete_with_code(client, registered, outbox)

    response = await client.post(
        "/v1/auth/login", json={"email": registered["email"], "password": registered["password"]}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_deleting_revokes_existing_sessions(client, registered, outbox):
    await _delete_with_code(client, registered, outbox)

    response = await client.post("/v1/auth/refresh", json={"refreshToken": registered["refresh"]})

    assert response.status_code == 401


async def test_access_token_stops_working_after_deletion(client, registered, outbox):
    """The JWT is still cryptographically valid for up to 15 minutes, so the
    user lookup is what has to reject it."""
    await _delete_with_code(client, registered, outbox)

    response = await client.post("/v1/account/delete/code", headers=registered["auth"])

    assert response.status_code == 401

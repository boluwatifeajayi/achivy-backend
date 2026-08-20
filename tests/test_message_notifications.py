"""A message should reach someone who is not looking at the app."""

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
def pushes():
    from app.adapters.push import get_push_sender

    sender = get_push_sender()
    sender.sent.clear()
    yield sender.sent
    sender.sent.clear()


async def thread(client, auth, other_id):
    return (await client.post("/v1/conversations", json={"userId": other_id}, headers=auth)).json()


async def say(client, auth, thread_id, text):
    return await client.post(
        f"/v1/conversations/{thread_id}/messages",
        json={"type": "text", "text": text},
        headers=auth,
    )


async def register_device(client, auth, token):
    return await client.post(
        "/v1/me/push-token", json={"token": token, "platform": "ios"}, headers=auth
    )


async def test_a_direct_message_notifies_the_recipient(client, registered, theo):
    room = await thread(client, registered["auth"], theo["user"]["id"])

    await say(client, registered["auth"], room["id"], "6am tomorrow?")

    inbox = (await client.get("/v1/notifications", headers=theo["auth"])).json()
    row = next(n for n in inbox["data"] if n["type"] == "message_received")
    assert row["target"] == {"type": "conversation", "id": room["id"], "title": "Maya Okonjo"}
    assert row["actors"][0]["handle"] == "mayao"


async def test_the_sender_is_not_notified(client, registered, theo):
    room = await thread(client, registered["auth"], theo["user"]["id"])

    await say(client, registered["auth"], room["id"], "hello")

    inbox = (await client.get("/v1/notifications", headers=registered["auth"])).json()
    assert not [n for n in inbox["data"] if n["type"] == "message_received"]


async def test_it_pushes_when_you_are_caught_up(client, registered, theo, pushes):
    await register_device(client, theo["auth"], "ExponentPushToken[theo]")
    room = await thread(client, registered["auth"], theo["user"]["id"])

    await say(client, registered["auth"], room["id"], "6am tomorrow?")

    assert len(pushes) == 1
    assert pushes[0].title == "Maya Okonjo"
    assert pushes[0].body == "6am tomorrow?"
    assert pushes[0].data == {
        "type": "message_received",
        "targetType": "conversation",
        "targetId": room["id"],
    }


async def test_a_burst_only_buzzes_once(client, registered, theo, pushes):
    """Five messages in a row is one interruption, not five."""
    await register_device(client, theo["auth"], "ExponentPushToken[theo]")
    room = await thread(client, registered["auth"], theo["user"]["id"])

    for i in range(5):
        await say(client, registered["auth"], room["id"], f"message {i}")

    assert len(pushes) == 1, [p.body for p in pushes]


async def test_reading_the_thread_re_arms_the_push(client, registered, theo, pushes):
    """Two messages eight hours apart are two things you want to know about.
    Catching up is what makes the next one worth a buzz."""
    await register_device(client, theo["auth"], "ExponentPushToken[theo]")
    room = await thread(client, registered["auth"], theo["user"]["id"])
    await say(client, registered["auth"], room["id"], "first")
    assert len(pushes) == 1

    await client.post(f"/v1/conversations/{room['id']}/read", json={}, headers=theo["auth"])
    await say(client, registered["auth"], room["id"], "second")

    assert len(pushes) == 2
    assert pushes[1].body == "second"


async def test_the_notification_row_still_collapses_per_conversation(client, registered, theo):
    """The list stays readable even though the pushes are gated separately."""
    room = await thread(client, registered["auth"], theo["user"]["id"])
    for i in range(4):
        await say(client, registered["auth"], room["id"], f"m{i}")

    inbox = (await client.get("/v1/notifications", headers=theo["auth"])).json()
    rows = [n for n in inbox["data"] if n["type"] == "message_received"]
    assert len(rows) == 1


async def test_a_shared_completion_says_so_rather_than_being_blank(
    client, registered, theo, pushes
):
    await register_device(client, theo["auth"], "ExponentPushToken[theo]")
    task = (
        await client.post(
            "/v1/tasks", json={"title": "Run 5k", "category": "fitness"}, headers=registered["auth"]
        )
    ).json()
    post = (
        await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"])
    ).json()["post"]
    room = await thread(client, registered["auth"], theo["user"]["id"])
    pushes.clear()

    await client.post(
        f"/v1/conversations/{room['id']}/messages",
        json={"type": "proof", "postId": post["id"]},
        headers=registered["auth"],
    )

    assert len(pushes) == 1
    assert pushes[0].body == "Shared a completion"


async def test_group_messages_notify_every_other_member(client, registered, theo, seeded_groups):
    for auth in (registered["auth"], theo["auth"]):
        await client.post("/v1/groups/morning-club/membership", headers=auth)
    room = (
        await client.post(
            "/v1/conversations", json={"groupId": "morning-club"}, headers=registered["auth"]
        )
    ).json()
    await client.post("/v1/conversations", json={"groupId": "morning-club"}, headers=theo["auth"])

    await say(client, registered["auth"], room["id"], "up before 7?")

    inbox = (await client.get("/v1/notifications", headers=theo["auth"])).json()
    row = next(n for n in inbox["data"] if n["type"] == "message_received")
    assert row["target"]["title"] == "Morning Club", "a group message is from the group"


async def test_push_disabled_silences_messages(client, registered, theo, pushes):
    await register_device(client, theo["auth"], "ExponentPushToken[theo]")
    await client.patch(
        "/v1/me/settings", json={"notifications": {"pushEnabled": False}}, headers=theo["auth"]
    )
    room = await thread(client, registered["auth"], theo["user"]["id"])

    await say(client, registered["auth"], room["id"], "hello")

    assert pushes == []


async def test_someone_with_no_device_is_notified_but_not_pushed(client, registered, theo, pushes):
    room = await thread(client, registered["auth"], theo["user"]["id"])

    await say(client, registered["auth"], room["id"], "hello")

    inbox = (await client.get("/v1/notifications", headers=theo["auth"])).json()
    assert [n for n in inbox["data"] if n["type"] == "message_received"]
    assert pushes == []

"""Conversations, messages, unread counts."""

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


async def open_thread(client, auth, other_id):
    return (await client.post("/v1/conversations", json={"userId": other_id}, headers=auth)).json()


async def test_opening_a_thread_twice_returns_the_same_one(client, registered, theo):
    """Idempotent from either side: two people tapping at once must not create
    two threads that then diverge."""
    first = await open_thread(client, registered["auth"], theo["user"]["id"])
    second = await open_thread(client, registered["auth"], theo["user"]["id"])
    from_other_side = await open_thread(client, theo["auth"], registered["user"]["id"])

    assert first["id"] == second["id"] == from_other_side["id"]


async def test_a_direct_thread_is_titled_by_the_other_person(client, registered, theo):
    """Perspective belongs to the reader, so each side sees the other's name."""
    mine = await open_thread(client, registered["auth"], theo["user"]["id"])
    theirs = await open_thread(client, theo["auth"], registered["user"]["id"])

    assert mine["title"] == "Theo Alvarez"
    assert theirs["title"] == "Maya Okonjo"


async def test_you_cannot_message_yourself(client, registered):
    response = await client.post(
        "/v1/conversations", json={"userId": registered["user"]["id"]}, headers=registered["auth"]
    )
    assert response.status_code == 400


async def test_sending_and_reading_a_message(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])

    sent = await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "6am tomorrow? no excuses"},
        headers=registered["auth"],
    )

    assert sent.status_code == 201
    body = sent.json()
    assert body["text"] == "6am tomorrow? no excuses"
    # senderId, never from: "me" | "them" — a cached "me" is a data leak.
    assert body["senderId"] == registered["user"]["id"]
    assert "from" not in body
    assert "isYou" not in body


async def test_client_id_is_echoed_so_the_bubble_is_replaced_not_duplicated(
    client, registered, theo
):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])

    response = await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "hey", "clientId": "local-42"},
        headers=registered["auth"],
    )

    assert response.json()["clientId"] == "local-42"


async def test_resending_the_same_client_id_does_not_duplicate(client, registered, theo):
    """A dropped response must not leave two identical bubbles."""
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    payload = {"type": "text", "text": "hey", "clientId": "local-42"}

    first = await client.post(
        f"/v1/conversations/{thread['id']}/messages", json=payload, headers=registered["auth"]
    )
    second = await client.post(
        f"/v1/conversations/{thread['id']}/messages", json=payload, headers=registered["auth"]
    )

    assert first.json()["id"] == second.json()["id"]
    page = await client.get(
        f"/v1/conversations/{thread['id']}/messages", headers=registered["auth"]
    )
    assert len(page.json()["data"]) == 1


async def test_unread_count_rises_for_the_recipient_only(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    for text in ("one", "two"):
        await client.post(
            f"/v1/conversations/{thread['id']}/messages",
            json={"type": "text", "text": text},
            headers=registered["auth"],
        )

    mine = (await client.get("/v1/conversations", headers=registered["auth"])).json()
    theirs = (await client.get("/v1/conversations", headers=theo["auth"])).json()

    assert mine[0]["unreadCount"] == 0, "your own messages are not unread to you"
    assert theirs[0]["unreadCount"] == 2


async def test_marking_read_zeroes_the_counter(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "hi"},
        headers=registered["auth"],
    )

    await client.post(f"/v1/conversations/{thread['id']}/read", json={}, headers=theo["auth"])

    inbox = (await client.get("/v1/conversations", headers=theo["auth"])).json()
    assert inbox[0]["unreadCount"] == 0


async def test_replying_clears_your_own_unread(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "hi"},
        headers=registered["auth"],
    )
    # Theo never opens the thread, just answers it.
    await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "hey"},
        headers=theo["auth"],
    )

    theirs = (await client.get("/v1/conversations", headers=theo["auth"])).json()
    mine = (await client.get("/v1/conversations", headers=registered["auth"])).json()

    assert theirs[0]["unreadCount"] == 0, "replying means you've caught up"
    assert mine[0]["unreadCount"] == 1


async def test_reading_up_to_a_message_keeps_later_ones_unread(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    ids = []
    for text in ("one", "two", "three"):
        sent = await client.post(
            f"/v1/conversations/{thread['id']}/messages",
            json={"type": "text", "text": text},
            headers=registered["auth"],
        )
        ids.append(sent.json()["id"])

    await client.post(
        f"/v1/conversations/{thread['id']}/read",
        json={"upToMessageId": ids[0]},
        headers=theo["auth"],
    )

    inbox = (await client.get("/v1/conversations", headers=theo["auth"])).json()
    assert inbox[0]["unreadCount"] == 2


async def test_inbox_is_ordered_most_recent_first(client, registered, theo, signup_payload):
    other = (
        await client.post(
            "/v1/auth/signup",
            json=signup_payload(email="mira@hey.com", name="Mira Okoye", handle="mira"),
        )
    ).json()["user"]
    first = await open_thread(client, registered["auth"], theo["user"]["id"])
    second = await open_thread(client, registered["auth"], other["id"])
    for thread in (first, second, first):
        await client.post(
            f"/v1/conversations/{thread['id']}/messages",
            json={"type": "text", "text": "yo"},
            headers=registered["auth"],
        )

    inbox = (await client.get("/v1/conversations", headers=registered["auth"])).json()
    assert [c["id"] for c in inbox] == [first["id"], second["id"]]


async def test_inbox_carries_a_preview(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "6am tomorrow? no excuses"},
        headers=registered["auth"],
    )

    inbox = (await client.get("/v1/conversations", headers=theo["auth"])).json()

    assert inbox[0]["lastMessage"]["preview"] == "6am tomorrow? no excuses"
    assert inbox[0]["lastMessage"]["senderId"] == registered["user"]["id"]


async def test_a_deep_link_needs_one_request(client, registered, theo):
    """The thread comes back alongside its messages."""
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "hi"},
        headers=registered["auth"],
    )

    page = (
        await client.get(f"/v1/conversations/{thread['id']}/messages", headers=theo["auth"])
    ).json()

    assert page["conversation"]["title"] == "Maya Okonjo"
    assert len(page["data"]) == 1
    assert page["pollIntervalSeconds"] == 4


async def test_messages_are_newest_first_and_paginate(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    for i in range(5):
        await client.post(
            f"/v1/conversations/{thread['id']}/messages",
            json={"type": "text", "text": f"m{i}"},
            headers=registered["auth"],
        )

    first = (
        await client.get(
            f"/v1/conversations/{thread['id']}/messages?limit=2", headers=registered["auth"]
        )
    ).json()
    second = (
        await client.get(
            f"/v1/conversations/{thread['id']}/messages?limit=2&cursor={first['nextCursor']}",
            headers=registered["auth"],
        )
    ).json()

    assert [m["text"] for m in first["data"]] == ["m4", "m3"]
    assert [m["text"] for m in second["data"]] == ["m2", "m1"]


async def test_sharing_a_completion(client, registered, theo):
    task = (
        await client.post(
            "/v1/tasks",
            json={"title": "Run 5k before work", "category": "fitness"},
            headers=registered["auth"],
        )
    ).json()
    post = (
        await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"])
    ).json()["post"]
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])

    response = await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "proof", "postId": post["id"]},
        headers=registered["auth"],
    )

    body = response.json()
    assert body["type"] == "proof"
    assert body["text"] is None
    assert body["proof"]["title"] == "Run 5k before work"
    assert body["proof"]["xp"] == 35


async def test_a_text_message_needs_text(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])

    response = await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "   "},
        headers=registered["auth"],
    )

    assert response.status_code == 400


async def test_outsiders_cannot_read_or_write(client, registered, theo, signup_payload):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    stranger = (
        await client.post("/v1/auth/signup", json=signup_payload(email="s@hey.com", handle="rosa"))
    ).json()
    auth = {"Authorization": f"Bearer {stranger['accessToken']}"}

    assert (
        await client.get(f"/v1/conversations/{thread['id']}/messages", headers=auth)
    ).status_code == 403
    assert (
        await client.post(
            f"/v1/conversations/{thread['id']}/messages",
            json={"type": "text", "text": "hi"},
            headers=auth,
        )
    ).status_code == 403


async def test_blocking_hides_the_thread_and_stops_messages(client, registered, theo):
    thread = await open_thread(client, registered["auth"], theo["user"]["id"])
    await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "hi"},
        headers=registered["auth"],
    )

    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    assert (await client.get("/v1/conversations", headers=registered["auth"])).json() == []
    assert (await client.get("/v1/conversations", headers=theo["auth"])).json() == []
    blocked_send = await client.post(
        f"/v1/conversations/{thread['id']}/messages",
        json={"type": "text", "text": "still here"},
        headers=theo["auth"],
    )
    assert blocked_send.status_code == 404


async def test_a_blocked_members_group_messages_are_hidden(client, registered, theo, seeded_groups):
    for auth in (registered["auth"], theo["auth"]):
        await client.post("/v1/groups/morning-club/membership", headers=auth)
    room = (
        await client.post(
            "/v1/conversations", json={"groupId": "morning-club"}, headers=registered["auth"]
        )
    ).json()
    await client.post("/v1/conversations", json={"groupId": "morning-club"}, headers=theo["auth"])
    for auth, text in ((registered["auth"], "hello all"), (theo["auth"], "theo says hi")):
        await client.post(
            f"/v1/conversations/{room['id']}/messages",
            json={"type": "text", "text": text},
            headers=auth,
        )

    before = (
        await client.get(f"/v1/conversations/{room['id']}/messages", headers=registered["auth"])
    ).json()["data"]
    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])
    after = (
        await client.get(f"/v1/conversations/{room['id']}/messages", headers=registered["auth"])
    ).json()["data"]

    assert {m["text"] for m in before} == {"hello all", "theo says hi"}
    assert {m["text"] for m in after} == {"hello all"}

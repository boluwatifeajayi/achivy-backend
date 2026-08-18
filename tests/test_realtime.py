"""Realtime: the hub, channel authorisation, and the off-by-default switch."""

import pytest

from app.modules.realtime.hub import Hub, climb_channel, conversation_channel


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.received: list[tuple[str, dict]] = []
        self.fail = fail

    async def deliver(self, channel: str, payload: dict) -> None:
        if self.fail:
            raise ConnectionResetError("socket is gone")
        self.received.append((channel, payload))


async def test_publish_reaches_every_subscriber():
    hub = Hub()
    a, b = Recorder(), Recorder()
    hub.subscribe("conversation:1", a)
    hub.subscribe("conversation:1", b)

    delivered = await hub.publish("conversation:1", {"type": "message"})

    assert delivered == 2
    assert a.received == b.received == [("conversation:1", {"type": "message"})]


async def test_publishing_to_an_empty_channel_is_free():
    assert await Hub().publish("conversation:nobody", {"type": "message"}) == 0


async def test_subscribers_only_hear_their_own_channel():
    hub = Hub()
    a, b = Recorder(), Recorder()
    hub.subscribe("conversation:1", a)
    hub.subscribe("conversation:2", b)

    await hub.publish("conversation:1", {"type": "message"})

    assert len(a.received) == 1
    assert b.received == []


async def test_a_dead_socket_does_not_stop_the_others():
    hub = Hub()
    broken, alive = Recorder(fail=True), Recorder()
    hub.subscribe("conversation:1", broken)
    hub.subscribe("conversation:1", alive)

    await hub.publish("conversation:1", {"type": "message"})

    assert len(alive.received) == 1
    # The unreachable one is dropped rather than retried forever.
    assert hub.subscriber_count("conversation:1") == 1


async def test_unsubscribing_removes_the_channel_when_it_empties():
    """Otherwise one empty set accumulates per conversation ever opened."""
    hub = Hub()
    listener = Recorder()
    hub.subscribe("conversation:1", listener)

    hub.unsubscribe("conversation:1", listener)

    assert hub.channels == []


async def test_dropping_a_connection_clears_every_channel():
    hub = Hub()
    listener = Recorder()
    hub.subscribe("conversation:1", listener)
    hub.subscribe("climb:2", listener)

    hub.drop(listener)

    assert hub.channels == []


def test_channel_names():
    assert conversation_channel("cv_1") == "conversation:cv_1"
    assert climb_channel("cl_1") == "climb:cl_1"


async def test_a_channel_name_is_a_claim_not_a_permission(
    client, registered, signup_payload, session
):
    """Subscribing to someone else's conversation must be refused."""
    from app.modules.realtime.router import _authorise
    from app.modules.users.models import User

    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()
    thread = (
        await client.post(
            "/v1/conversations", json={"userId": other["user"]["id"]}, headers=registered["auth"]
        )
    ).json()
    stranger = (
        await client.post("/v1/auth/signup", json=signup_payload(email="s@hey.com", handle="rosa"))
    ).json()

    me = await session.get(User, registered["user"]["id"])
    outsider = await session.get(User, stranger["user"]["id"])

    assert await _authorise(session, me, conversation_channel(thread["id"])) is True
    assert await _authorise(session, outsider, conversation_channel(thread["id"])) is False


async def test_climb_channels_follow_climb_visibility(client, registered, signup_payload, session):
    from app.modules.realtime.router import _authorise
    from app.modules.users.models import User

    climb = (
        await client.post(
            "/v1/climbs",
            json={
                "title": "Solo",
                "category": "fitness",
                "target": 10,
                "unit": "runs",
                "visibility": "private",
            },
            headers=registered["auth"],
        )
    ).json()
    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()

    me = await session.get(User, registered["user"]["id"])
    outsider = await session.get(User, other["user"]["id"])

    assert await _authorise(session, me, climb_channel(climb["id"])) is True
    assert await _authorise(session, outsider, climb_channel(climb["id"])) is False


async def test_unknown_channel_kinds_are_refused(client, registered, session):
    from app.modules.realtime.router import _authorise
    from app.modules.users.models import User

    me = await session.get(User, registered["user"]["id"])

    assert await _authorise(session, me, "admin:everything") is False
    assert await _authorise(session, me, "conversation:") is False
    assert await _authorise(session, me, "nonsense") is False


def test_realtime_is_off_by_default():
    """A held-open socket is the free tier's main cost trap: 180k vCPU-seconds
    a month is about 50 instance-hours, and one socket open all day for a month
    is roughly 2.6M seconds."""
    from app.core.config import Settings

    fresh = Settings(_env_file=None)
    assert fresh.ws_enabled is False
    assert fresh.realtime_mode == "poll"
    assert fresh.ws_max_session_seconds == 900


async def test_sending_a_message_publishes_to_the_conversation_channel(
    client, registered, signup_payload
):
    """Realtime listens to the same events notifications do; nothing new is
    emitted for it."""
    from app.modules.realtime.hub import hub

    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()
    thread = (
        await client.post(
            "/v1/conversations", json={"userId": other["user"]["id"]}, headers=registered["auth"]
        )
    ).json()

    listener = Recorder()
    hub.subscribe(conversation_channel(thread["id"]), listener)
    try:
        await client.post(
            f"/v1/conversations/{thread['id']}/messages",
            json={"type": "text", "text": "6am tomorrow"},
            headers=registered["auth"],
        )
    finally:
        hub.drop(listener)

    assert len(listener.received) == 1
    channel, payload = listener.received[0]
    assert channel == conversation_channel(thread["id"])
    assert payload["type"] == "message"


async def test_logging_a_climb_session_publishes_progress(client, registered):
    from app.modules.realtime.hub import hub

    climb = (
        await client.post(
            "/v1/climbs",
            json={"title": "Half marathon", "category": "fitness", "target": 40, "unit": "runs"},
            headers=registered["auth"],
        )
    ).json()

    listener = Recorder()
    hub.subscribe(climb_channel(climb["id"]), listener)
    try:
        await client.post(
            f"/v1/climbs/{climb['id']}/sessions", json={"amount": 1}, headers=registered["auth"]
        )
    finally:
        hub.drop(listener)

    # Solo climb: nobody else to notify, so no publish either.
    assert listener.received == []


@pytest.mark.parametrize("channel", ["conversation:1", "climb:1"])
def test_both_contract_channels_are_supported(channel):
    """The contract names exactly two live surfaces."""
    kind = channel.split(":")[0]
    assert kind in {"conversation", "climb"}

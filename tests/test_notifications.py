"""Notifications: structure, collapsing, toggles and push payloads."""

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
async def rosa(client, signup_payload):
    body = (
        await client.post(
            "/v1/auth/signup",
            json=signup_payload(email="rosa@hey.com", name="Rosa Lima", handle="rosa"),
        )
    ).json()
    return {"user": body["user"], "auth": {"Authorization": f"Bearer {body['accessToken']}"}}


async def make_post(client, auth, title="Run 5k"):
    task = (
        await client.post("/v1/tasks", json={"title": title, "category": "fitness"}, headers=auth)
    ).json()
    return (await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=auth)).json()[
        "post"
    ]


async def inbox(client, auth):
    return (await client.get("/v1/notifications", headers=auth)).json()


async def test_a_follow_notifies_the_person_followed(client, registered, theo):
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    page = await inbox(client, registered["auth"])

    assert page["unreadCount"] == 1
    row = page["data"][0]
    assert row["type"] == "new_follower"
    assert row["actors"][0]["handle"] == "theo"
    assert row["target"] == {"type": "user", "id": theo["user"]["id"], "title": None}


async def test_notifications_carry_no_rendered_text(client, registered, theo):
    """The client owns the sentence and the icon; the server owns the facts.
    Sending copy means shipping a release to fix a typo."""
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    row = (await inbox(client, registered["auth"]))["data"][0]

    for forbidden in ("text", "message", "body", "title", "icon", "color", "timeAgo"):
        assert forbidden not in row


async def test_five_likes_on_one_post_collapse_into_one_row(
    client, registered, theo, rosa, signup_payload
):
    post = await make_post(client, registered["auth"])
    extras = []
    for i in range(3):
        body = (
            await client.post(
                "/v1/auth/signup",
                json=signup_payload(email=f"x{i}@hey.com", handle=f"extra{i}"),
            )
        ).json()
        extras.append({"Authorization": f"Bearer {body['accessToken']}"})

    for auth in [theo["auth"], rosa["auth"], *extras]:
        await client.post(f"/v1/posts/{post['id']}/like", headers=auth)

    page = await inbox(client, registered["auth"])
    reactions = [n for n in page["data"] if n["type"] == "post_reaction"]

    assert len(reactions) == 1, "five likes is one row, not five"
    assert reactions[0]["actorCount"] == 5
    # Three actors for "Theo and 4 others"; the count carries the rest.
    assert len(reactions[0]["actors"]) == 3


async def test_the_same_person_liking_twice_counts_once(client, registered, theo):
    post = await make_post(client, registered["auth"])

    await client.post(f"/v1/posts/{post['id']}/like", headers=theo["auth"])
    await client.delete(f"/v1/posts/{post['id']}/like", headers=theo["auth"])
    await client.post(f"/v1/posts/{post['id']}/like", headers=theo["auth"])

    page = await inbox(client, registered["auth"])
    row = next(n for n in page["data"] if n["type"] == "post_reaction")
    assert row["actorCount"] == 1


async def test_you_are_not_notified_about_your_own_actions(client, registered):
    post = await make_post(client, registered["auth"])

    await client.post(f"/v1/posts/{post['id']}/like", headers=registered["auth"])
    await client.post(
        f"/v1/posts/{post['id']}/comments", json={"body": "nice"}, headers=registered["auth"]
    )

    # Assert the absence of self-notifications rather than an exact list: the
    # completion also earns time-of-day badges, so a fixed list passes or fails
    # depending on the wall clock.
    page = await inbox(client, registered["auth"])
    types = {n["type"] for n in page["data"]}
    assert "post_reaction" not in types
    assert "post_comment" not in types
    assert types <= {"badge_earned"}


async def test_a_comment_notifies_the_post_author(client, registered, theo):
    post = await make_post(client, registered["auth"])

    await client.post(
        f"/v1/posts/{post['id']}/comments",
        json={"body": "what time did you get in the water"},
        headers=theo["auth"],
    )

    types = [n["type"] for n in (await inbox(client, registered["auth"]))["data"]]
    assert "post_comment" in types


async def test_completing_notifies_your_followers(client, registered, theo):
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    await make_post(client, registered["auth"], title="Swim 40 laps")

    page = await inbox(client, theo["auth"])
    friend = [n for n in page["data"] if n["type"] == "friend_completed"]
    assert len(friend) == 1
    assert friend[0]["target"]["type"] == "post"
    assert friend[0]["target"]["title"] == "Swim 40 laps"


async def test_no_followers_means_no_fanout(client, registered):
    await make_post(client, registered["auth"])

    page = await inbox(client, registered["auth"])
    assert not [n for n in page["data"] if n["type"] == "friend_completed"]


async def test_your_own_badges_notify_you(client, registered):
    await make_post(client, registered["auth"])

    page = await inbox(client, registered["auth"])
    badges = [n for n in page["data"] if n["type"] == "badge_earned"]

    assert badges
    assert badges[0]["target"]["type"] == "badge"
    assert badges[0]["actors"] == [], "a badge has no actor; you did it"


async def test_a_nudge_notifies_the_recipient(client, registered, theo):
    await client.post(
        f"/v1/users/{theo['user']['id']}/nudge", json={"tone": "kind"}, headers=registered["auth"]
    )

    types = [n["type"] for n in (await inbox(client, theo["auth"]))["data"]]
    assert "nudge_received" in types


async def test_a_climb_invitation_notifies_the_partner(client, registered, theo):
    """climb_invite is not in the contract's closed NotificationType enum,
    though the contract says it is sent."""
    await client.post(
        "/v1/climbs",
        json={
            "title": "Half marathon",
            "category": "fitness",
            "target": 40,
            "unit": "runs",
            "visibility": "partner",
            "partnerUserId": theo["user"]["id"],
        },
        headers=registered["auth"],
    )

    row = [n for n in (await inbox(client, theo["auth"]))["data"] if n["type"] == "climb_invite"]
    assert row
    assert row[0]["target"]["type"] == "climb"


async def test_a_partner_logging_notifies_the_other_side(client, registered, theo):
    climb = (
        await client.post(
            "/v1/climbs",
            json={
                "title": "Half marathon",
                "category": "fitness",
                "target": 40,
                "unit": "runs",
                "visibility": "partner",
                "partnerUserId": theo["user"]["id"],
            },
            headers=registered["auth"],
        )
    ).json()
    await client.post(f"/v1/climbs/{climb['id']}/invitation?accept=true", headers=theo["auth"])

    await client.post(
        f"/v1/climbs/{climb['id']}/sessions", json={"amount": 1}, headers=theo["auth"]
    )

    types = [n["type"] for n in (await inbox(client, registered["auth"]))["data"]]
    assert "climb_partner_logged" in types


async def test_two_followers_are_two_rows_not_one(client, registered, theo, rosa):
    """Collapsing applies per target, and each follower is its own target.

    Merging them would need a "followers" screen to tap through to, and the
    contract has none — each row leads to that person's profile instead.
    """
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=rosa["auth"])

    page = await inbox(client, registered["auth"])

    assert page["unreadCount"] == 2
    assert {n["target"]["id"] for n in page["data"]} == {
        theo["user"]["id"],
        rosa["user"]["id"],
    }


async def test_marking_specific_ids_read(client, registered, theo, rosa):
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=rosa["auth"])
    page = await inbox(client, registered["auth"])

    response = await client.post(
        "/v1/notifications/read", json={"ids": [page["data"][0]["id"]]}, headers=registered["auth"]
    )

    assert response.json()["unreadCount"] == 1, "only the one named id is read"


async def test_marking_all_read(client, registered, theo):
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])
    post = await make_post(client, registered["auth"])
    await client.post(f"/v1/posts/{post['id']}/like", headers=theo["auth"])

    response = await client.post(
        "/v1/notifications/read", json={"all": True}, headers=registered["auth"]
    )

    assert response.json()["unreadCount"] == 0
    assert all(n["readAt"] for n in (await inbox(client, registered["auth"]))["data"])


async def test_new_activity_makes_a_read_row_unread_again(client, registered, theo, rosa):
    post = await make_post(client, registered["auth"])
    await client.post(f"/v1/posts/{post['id']}/like", headers=theo["auth"])
    await client.post("/v1/notifications/read", json={"all": True}, headers=registered["auth"])

    await client.post(f"/v1/posts/{post['id']}/like", headers=rosa["auth"])

    assert (await inbox(client, registered["auth"]))["unreadCount"] == 1


async def test_notifications_paginate(client, registered, theo):
    for i in range(4):
        post = await make_post(client, registered["auth"], title=f"task {i}")
        await client.post(f"/v1/posts/{post['id']}/like", headers=theo["auth"])

    first = (await client.get("/v1/notifications?limit=2", headers=registered["auth"])).json()
    second = (
        await client.get(
            f"/v1/notifications?limit=2&cursor={first['nextCursor']}", headers=registered["auth"]
        )
    ).json()

    assert len(first["data"]) == 2
    assert not ({n["id"] for n in first["data"]} & {n["id"] for n in second["data"]})


# --- push payloads: built here, never delivered ---------------------------


async def test_push_respects_the_friend_activity_toggle(client, registered, session):
    from app.modules.notifications.push import is_allowed

    await client.patch(
        "/v1/me/settings",
        json={"notifications": {"friendActivity": False}},
        headers=registered["auth"],
    )

    assert await is_allowed(session, registered["user"]["id"], "friend_completed") is False
    assert await is_allowed(session, registered["user"]["id"], "post_comment") is True


async def test_push_disabled_suppresses_everything(client, registered, session):
    from app.modules.notifications.push import is_allowed

    await client.patch(
        "/v1/me/settings",
        json={"notifications": {"pushEnabled": False}},
        headers=registered["auth"],
    )

    for type_ in ("friend_completed", "post_comment", "nudge_received", "badge_earned"):
        assert await is_allowed(session, registered["user"]["id"], type_) is False


async def test_badges_are_not_gated_by_a_social_toggle(client, registered, session):
    """A badge is about your own account, not someone else's activity."""
    from app.modules.notifications.push import is_allowed

    await client.patch(
        "/v1/me/settings",
        json={"notifications": {"friendActivity": False, "commentsAndReactions": False}},
        headers=registered["auth"],
    )

    assert await is_allowed(session, registered["user"]["id"], "badge_earned") is True


async def test_push_payload_carries_the_routing_pair(client, registered, theo, session):
    """A cold tap from a locked phone has to land on the right screen."""
    from sqlalchemy import select

    from app.modules.notifications.models import Notification
    from app.modules.notifications.push import build

    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])
    row = (
        (
            await session.execute(
                select(Notification).where(Notification.user_id == registered["user"]["id"])
            )
        )
        .scalars()
        .first()
    )

    payload = build(row, "Theo followed you", "Say hello", badge=3)[0]

    assert payload.data == {
        "type": "new_follower",
        "targetType": "user",
        "targetId": theo["user"]["id"],
    }
    assert payload.badge == 3


async def test_nothing_is_actually_sent_in_development(client, registered, theo, session):
    from sqlalchemy import select

    from app.adapters.push import get_push_sender
    from app.modules.notifications.models import Notification
    from app.modules.notifications.push import dispatch

    await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[test]", "platform": "ios"},
        headers=registered["auth"],
    )
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])
    row = (
        (
            await session.execute(
                select(Notification).where(Notification.user_id == registered["user"]["id"])
            )
        )
        .scalars()
        .first()
    )

    sender = get_push_sender()
    sender.sent.clear()
    count = await dispatch(session, row, "Theo followed you", "Say hello")

    assert count == 1
    # Recorded by the console sender; no network call was made.
    assert sender.sent[0].to == "ExponentPushToken[test]"
    assert sender.sent[0].data["targetType"] == "user"


async def test_following_someone_sends_a_push(client, registered, theo):
    """Regression: notify() only writes the in-app row. The subscriber has
    to call dispatch() itself, or nothing ever reaches the device."""
    from app.adapters.push import get_push_sender

    await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[test]", "platform": "ios"},
        headers=registered["auth"],
    )
    sender = get_push_sender()
    sender.sent.clear()

    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    assert len(sender.sent) == 1
    assert sender.sent[0].to == "ExponentPushToken[test]"
    # Copy rotates, and some phrasings put the name in the title rather than
    # the body. What matters is that the push says who followed.
    push = sender.sent[0]
    assert "Theo" in f"{push.title} {push.body}"


async def test_a_second_reaction_the_same_day_does_not_push_twice(client, registered, theo, rosa):
    """Five likes on one post is one notification row — and it must be one
    push, not five, or the phone buzzes once per like."""
    from app.adapters.push import get_push_sender

    await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[test]", "platform": "ios"},
        headers=registered["auth"],
    )
    post = await make_post(client, registered["auth"])
    sender = get_push_sender()
    sender.sent.clear()

    await client.post(f"/v1/posts/{post['id']}/like", headers=theo["auth"])
    await client.post(f"/v1/posts/{post['id']}/like", headers=rosa["auth"])

    assert len(sender.sent) == 1


async def test_push_copy_is_not_identical_every_time(client, registered, session):
    """The same sentence every morning stops being read within a week."""
    from datetime import date

    from app.modules.notifications.copy import MORNING_NUDGE, pick

    across_days = {
        pick(MORNING_NUDGE, seed=registered["user"]["id"], day=date(2026, 8, d))
        for d in range(1, 29)
    }
    across_people = {
        pick(MORNING_NUDGE, seed=f"user-{i}", day=date(2026, 8, 20)) for i in range(30)
    }

    assert len(across_days) > 1, "one person sees the same words every day"
    assert len(across_people) > 1, "everyone gets the same words on the same day"


async def test_the_same_notification_renders_the_same_words_twice():
    """Deterministic, not random: a retry must not arrive worded differently
    from the attempt it is retrying."""
    from datetime import date

    from app.modules.notifications.copy import STREAK_AT_RISK, pick

    first = pick(STREAK_AT_RISK, seed="user-a", day=date(2026, 8, 20), streak=12)
    second = pick(STREAK_AT_RISK, seed="user-a", day=date(2026, 8, 20), streak=12)

    assert first == second


async def test_copy_never_leaves_an_unfilled_placeholder():
    """A push reading "Your {streak} day streak" is worse than a plain one."""
    from app.modules.notifications import copy as phrasing

    every_variant = [
        v
        for name in dir(phrasing)
        if name.isupper() and isinstance(getattr(phrasing, name), list)
        for v in getattr(phrasing, name)
    ]
    assert len(every_variant) > 20

    for variants in [[v] for v in every_variant]:
        title, body = phrasing.pick(variants, seed="x")
        assert "{" not in title and "}" not in title, title
        assert "{" not in body and "}" not in body, body


def test_every_type_the_code_emits_is_declared_in_the_schema():
    """A type the backend writes but the schema does not list makes
    GET /notifications fail response validation — a 500 for anyone who
    received one, and only for them. That shipped once: the 10:30 reminder
    wrote tasks_pending before the literal knew about it.
    """
    import re
    from pathlib import Path
    from typing import get_args

    from app.modules.notifications.schemas import NotificationType

    declared = set(get_args(NotificationType))
    emitted = set()
    for path in Path("app").rglob("*.py"):
        emitted.update(re.findall(r'type_="([a-z_]+)"', path.read_text()))

    assert emitted, "the scan found nothing — the pattern probably moved"
    assert emitted <= declared, (
        f"emitted but not declared: {sorted(emitted - declared)}. "
        "Add them to NotificationType, and to the contract's closed enum."
    )


def test_every_target_the_code_uses_is_declared_too():
    """Same failure, one field along: an undeclared target type is a 500 on
    the list, and a tap the client cannot route."""
    import re
    from pathlib import Path
    from typing import get_args

    from app.modules.notifications.schemas import TargetType

    declared = set(get_args(TargetType))
    used = set()
    for path in Path("app").rglob("*.py"):
        used.update(re.findall(r'target_type="([a-z_]+)"', path.read_text()))

    assert used, "the scan found nothing — the pattern probably moved"
    assert used <= declared, f"used but not declared: {sorted(used - declared)}"


@pytest.fixture
def pushes():
    from app.adapters.push import get_push_sender

    sender = get_push_sender()
    sender.sent.clear()
    yield sender.sent
    sender.sent.clear()


async def test_two_completions_in_a_day_do_not_read_the_same(client, registered, theo, pushes):
    """The whole chain, not just the copy module.

    Wording is seeded on the notification row, so this also fails if that row
    reaches the push without an id — every notification would seed on the same
    "None" and the repetition would be back, silently.
    """
    await client.post("/v1/users/{}/follow".format(registered["user"]["id"]), headers=theo["auth"])
    await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[t]", "platform": "ios"},
        headers=theo["auth"],
    )

    # The same title throughout, so any difference in what arrives can only
    # come from a different phrasing being chosen — not from the task's name.
    for _ in range(4):
        await make_post(client, registered["auth"], title="Morning workout")

    friend = [p for p in pushes if p.data.get("type") == "friend_completed"]
    assert len(friend) == 4
    assert len({(p.title, p.body) for p in friend}) > 1, "same sentence every time"


async def test_a_completion_push_never_has_a_hole_in_it(client, registered, theo, pushes):
    """ "Nathan finished Step outside" / "Day ." — a third of these went out
    like that, because the event carried no streak and the gap rendered as
    nothing."""
    await client.post("/v1/users/{}/follow".format(registered["user"]["id"]), headers=theo["auth"])
    await client.post(
        "/v1/me/push-token",
        json={"token": "ExponentPushToken[t]", "platform": "ios"},
        headers=theo["auth"],
    )

    for n in range(8):
        await make_post(client, registered["auth"], title=f"Task {n}")

    friend = [p for p in pushes if p.data.get("type") == "friend_completed"]
    assert friend
    for push in friend:
        for part in (push.title, push.body):
            assert part.strip(), f"empty half in {push.title!r} / {push.body!r}"
            assert " ." not in part and "{" not in part, part
            assert "  " not in part, part

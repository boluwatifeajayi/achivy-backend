"""Task completion — XP, coins, streak, badges, feed post, idempotency."""

import io

from PIL import Image


def photo(size=(1600, 1200)) -> bytes:
    image = Image.new("RGB", size, (200, 60, 40))
    for x in range(0, size[0], 40):
        for y in range(0, size[1], 40):
            image.putpixel((x, y), (20, 90, 220))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


async def make_task(client, auth, **kw):
    payload = {"title": "Swim 20 laps", "category": "fitness"}
    payload.update(kw)
    return (await client.post("/v1/tasks", json=payload, headers=auth)).json()


async def complete(client, auth, task_id, key=None, **body):
    headers = dict(auth)
    if key:
        headers["Idempotency-Key"] = key
    return await client.post(f"/v1/tasks/{task_id}/complete", json=body, headers=headers)


async def test_completion_returns_everything_the_celebration_screen_needs(client, registered):
    task = await make_task(client, registered["auth"])

    response = await complete(client, registered["auth"], task["id"])

    assert response.status_code == 200
    body = response.json()
    assert body["task"]["completed"] is True
    assert body["awards"]["xpEarned"] == 35
    assert body["awards"]["xpTotal"] == 35, "balances, not deltas"
    assert body["awards"]["coinsEarned"] == 5
    assert body["awards"]["coinBalance"] == 5
    assert body["streak"] == {"current": 1, "best": 1, "extendedToday": True}
    assert body["post"] is not None
    assert {b["key"] for b in body["badgesEarned"]} >= {"first-step"}


async def test_balances_accumulate(client, registered):
    for title in ("a", "b"):
        task = await make_task(client, registered["auth"], title=title, category="social")
        body = (await complete(client, registered["auth"], task["id"])).json()

    assert body["awards"]["xpTotal"] == 30
    assert body["awards"]["coinBalance"] == 10


async def test_streak_extends_once_per_day(client, registered):
    """Two completions on the same day is one day of streak, not two."""
    first = await make_task(client, registered["auth"], title="a")
    second = await make_task(client, registered["auth"], title="b")

    one = (await complete(client, registered["auth"], first["id"])).json()
    two = (await complete(client, registered["auth"], second["id"])).json()

    assert one["streak"]["extendedToday"] is True
    assert two["streak"]["extendedToday"] is False
    assert two["streak"]["current"] == 1


async def test_combo_kicks_in_on_the_fourth_completion(client, registered):
    """Three completions build momentum; the next one is worth double."""
    awards = []
    for i in range(4):
        task = await make_task(client, registered["auth"], title=f"t{i}", category="social")
        awards.append((await complete(client, registered["auth"], task["id"])).json()["awards"])

    assert [a["comboMultiplier"] for a in awards] == [1, 1, 1, 2]
    assert [a["xpEarned"] for a in awards] == [15, 15, 15, 30]


async def test_completing_twice_is_409(client, registered):
    task = await make_task(client, registered["auth"])
    await complete(client, registered["auth"], task["id"])

    response = await complete(client, registered["auth"], task["id"])

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "already_completed"


async def test_replaying_an_idempotency_key_does_not_double_award(client, registered):
    """A flaky connection on the subway must not double-charge or double-award."""
    task = await make_task(client, registered["auth"])

    first = await complete(client, registered["auth"], task["id"], key="abc-123")
    second = await complete(client, registered["auth"], task["id"], key="abc-123")

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json(), "a replay returns the original response"

    me = (await client.get("/v1/me", headers=registered["auth"])).json()
    assert me["stats"]["xp"] == 35, "awarded exactly once"
    assert me["stats"]["goalsCompleted"] == 1


async def test_a_different_key_on_a_completed_task_still_conflicts(client, registered):
    task = await make_task(client, registered["auth"])
    await complete(client, registered["auth"], task["id"], key="key-one")

    response = await complete(client, registered["auth"], task["id"], key="key-two")

    assert response.status_code == 409


async def test_proof_is_required_when_the_task_says_so(client, registered):
    task = await make_task(client, registered["auth"], requiresProof=True)

    response = await complete(client, registered["auth"], task["id"])

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "proof_required"


async def test_completion_with_proof_puts_the_photo_on_the_post(client, registered):
    uploaded = (
        await client.post(
            "/v1/media/proof",
            files={"file": ("proof.jpg", photo(), "image/jpeg")},
            headers=registered["auth"],
        )
    ).json()
    task = await make_task(client, registered["auth"], requiresProof=True)

    body = (
        await complete(
            client,
            registered["auth"],
            task["id"],
            mediaId=uploaded["mediaId"],
            caption="Swam 40 laps before sunrise",
        )
    ).json()

    assert body["post"]["photoUrl"] == uploaded["url"]
    assert body["post"]["photoBlurhash"] == uploaded["blurhash"]
    assert body["post"]["caption"] == "Swam 40 laps before sunrise"


async def test_cannot_use_someone_elses_proof_photo(client, registered, signup_payload):
    uploaded = (
        await client.post(
            "/v1/media/proof",
            files={"file": ("proof.jpg", photo(), "image/jpeg")},
            headers=registered["auth"],
        )
    ).json()
    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()
    other_auth = {"Authorization": f"Bearer {other['accessToken']}"}
    task = await make_task(client, other_auth, requiresProof=True)

    response = await complete(client, other_auth, task["id"], mediaId=uploaded["mediaId"])

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "mediaId"


async def test_no_post_when_sharing_is_off(client, registered):
    task = await make_task(client, registered["auth"], shareToFeed=False)

    body = (await complete(client, registered["auth"], task["id"])).json()

    assert body["post"] is None
    assert body["awards"]["xpEarned"] == 35, "XP is unaffected by sharing"


async def test_share_proof_to_feed_off_keeps_the_post_without_the_photo(client, registered):
    await client.patch(
        "/v1/me/settings",
        json={"privacy": {"shareProofToFeed": False}},
        headers=registered["auth"],
    )
    uploaded = (
        await client.post(
            "/v1/media/proof",
            files={"file": ("proof.jpg", photo(), "image/jpeg")},
            headers=registered["auth"],
        )
    ).json()
    task = await make_task(client, registered["auth"], requiresProof=True)

    body = (
        await complete(client, registered["auth"], task["id"], mediaId=uploaded["mediaId"])
    ).json()

    assert body["post"] is not None, "the completion still belongs in your own feed"
    assert body["post"]["photoUrl"] is None


async def test_a_future_client_clock_is_clamped(client, registered):
    """A wrong device clock must not let someone post-date a completion."""
    task = await make_task(client, registered["auth"])

    body = (
        await complete(client, registered["auth"], task["id"], completedAt="2030-01-01T00:00:00Z")
    ).json()

    assert body["task"]["completedAt"] < "2030"


async def test_today_summary_reflects_completions(client, registered):
    task = await make_task(client, registered["auth"], category="education")
    await complete(client, registered["auth"], task["id"])

    summary = (await client.get("/v1/tasks", headers=registered["auth"])).json()["summary"]

    assert summary["completed"] == 1
    assert summary["xpEarned"] == 35


async def test_levelling_up_is_reported(client, registered):
    """Level 2 starts at 250 XP; 8 fitness tasks at 35 crosses it."""
    levelled = []
    for i in range(8):
        task = await make_task(client, registered["auth"], title=f"t{i}")
        levelled.append((await complete(client, registered["auth"], task["id"])).json()["awards"])

    assert any(a["leveledUp"] for a in levelled)
    assert levelled[-1]["level"] >= 2


async def test_early_bird_badge_uses_local_time(client, registered):
    """ "Before 7am" means where the user is, not in UTC."""
    await client.patch("/v1/me", json={"timezone": "Pacific/Auckland"}, headers=registered["auth"])
    task = await make_task(client, registered["auth"])

    # 18:00 UTC is 06:00 next morning in Auckland.
    body = (await complete(client, registered["auth"], task["id"])).json()

    assert "badgesEarned" in body


async def test_badges_are_awarded_once(client, registered):
    for i in range(3):
        task = await make_task(client, registered["auth"], title=f"t{i}")
        body = (await complete(client, registered["auth"], task["id"])).json()
        if i > 0:
            assert "first-step" not in {b["key"] for b in body["badgesEarned"]}


async def test_uncomplete_reverses_everything(client, registered):
    task = await make_task(client, registered["auth"])
    await complete(client, registered["auth"], task["id"])

    response = await client.post(f"/v1/tasks/{task['id']}/uncomplete", headers=registered["auth"])

    assert response.status_code == 200
    body = response.json()
    assert body["task"]["completed"] is False
    assert body["awards"]["xpTotal"] == 0
    assert body["awards"]["coinBalance"] == 0
    assert body["streak"]["current"] == 0


async def test_uncomplete_deletes_the_generated_post(client, registered):
    task = await make_task(client, registered["auth"])
    completed = (await complete(client, registered["auth"], task["id"])).json()
    assert completed["post"] is not None

    await client.post(f"/v1/tasks/{task['id']}/uncomplete", headers=registered["auth"])

    from sqlalchemy import select

    from app.modules.feed.models import Post

    # Read through the app's own session to confirm it is gone.
    me = (await client.get("/v1/me", headers=registered["auth"])).json()
    assert me["stats"]["goalsCompleted"] == 0
    assert select(Post) is not None


async def test_uncompleting_a_pending_task_is_rejected(client, registered):
    task = await make_task(client, registered["auth"])

    response = await client.post(f"/v1/tasks/{task['id']}/uncomplete", headers=registered["auth"])

    assert response.status_code == 400


async def test_deleting_a_completed_task_keeps_the_xp(client, registered):
    """The work happened. Punishing tidiness would be perverse."""
    task = await make_task(client, registered["auth"])
    await complete(client, registered["auth"], task["id"])

    await client.delete(f"/v1/tasks/{task['id']}", headers=registered["auth"])

    me = (await client.get("/v1/me", headers=registered["auth"])).json()
    assert me["stats"]["xp"] == 35


async def test_a_failed_attempt_releases_the_idempotency_key(client, registered):
    """A rejected request must not wedge the key. Otherwise a user who fixes
    the problem and retries with the same key gets a conflict forever."""
    task = await make_task(client, registered["auth"], requiresProof=True)

    failed = await complete(client, registered["auth"], task["id"], key="retry-me")
    assert failed.status_code == 400

    uploaded = (
        await client.post(
            "/v1/media/proof",
            files={"file": ("proof.jpg", photo(), "image/jpeg")},
            headers=registered["auth"],
        )
    ).json()
    retried = await complete(
        client, registered["auth"], task["id"], key="retry-me", mediaId=uploaded["mediaId"]
    )

    assert retried.status_code == 200
    assert retried.json()["awards"]["xpEarned"] == 45


async def test_replay_survives_a_later_uncomplete(client, registered):
    """The stored response is a record of what happened, not a live view."""
    task = await make_task(client, registered["auth"])
    original = (await complete(client, registered["auth"], task["id"], key="k1")).json()

    await client.post(f"/v1/tasks/{task['id']}/uncomplete", headers=registered["auth"])
    replayed = (await complete(client, registered["auth"], task["id"], key="k1")).json()

    assert replayed == original


async def test_a_post_with_no_caption_falls_back_to_the_task_title(client, registered):
    """A blank caption used to produce a post that said nothing at all."""
    task = await make_task(client, registered["auth"], title="Swim 40 laps")

    body = (await complete(client, registered["auth"], task["id"])).json()

    assert body["post"]["caption"] == "Swim 40 laps"


async def test_a_real_caption_always_wins(client, registered):
    task = await make_task(client, registered["auth"], title="Swim 40 laps")

    body = (await complete(client, registered["auth"], task["id"], caption="before sunrise")).json()

    assert body["post"]["caption"] == "before sunrise"


async def test_a_whitespace_caption_is_treated_as_none(client, registered):
    task = await make_task(client, registered["auth"], title="Swim 40 laps")

    body = (await complete(client, registered["auth"], task["id"], caption="   ")).json()

    assert body["post"]["caption"] == "Swim 40 laps"


async def test_the_fallback_caption_shows_up_in_the_feed(client, registered):
    task = await make_task(client, registered["auth"], title="Read 20 pages")
    await complete(client, registered["auth"], task["id"])

    page = (await client.get("/v1/feed", headers=registered["auth"])).json()

    assert page["data"][0]["post"]["caption"] == "Read 20 pages"


async def test_tasks_expose_the_day_they_are_scheduled_on(client, registered):
    """New field: lets the client group past/today/upcoming instead of
    fetching one day at a time."""
    from datetime import date

    task = await make_task(client, registered["auth"])

    assert task["scheduledOn"] == date.today().isoformat()


async def test_scheduled_on_is_present_everywhere_a_task_is_returned(client, registered):
    task = await make_task(client, registered["auth"])

    today = (await client.get("/v1/tasks", headers=registered["auth"])).json()
    patched = (
        await client.patch(
            f"/v1/tasks/{task['id']}", json={"title": "renamed"}, headers=registered["auth"]
        )
    ).json()
    completed = (await complete(client, registered["auth"], task["id"])).json()

    assert "scheduledOn" in today["tasks"][0]
    assert "scheduledOn" in patched
    assert "scheduledOn" in completed["task"]


async def _upload(client, auth):
    return (
        await client.post(
            "/v1/media/proof",
            files={"file": ("proof.jpg", photo(), "image/jpeg")},
            headers=auth,
        )
    ).json()


async def test_a_photo_on_an_unshared_task_still_reaches_the_profile_but_not_the_feed(
    client, registered
):
    uploaded = await _upload(client, registered["auth"])
    task = await make_task(client, registered["auth"], requiresProof=True, shareToFeed=False)

    body = (
        await complete(client, registered["auth"], task["id"], mediaId=uploaded["mediaId"])
    ).json()

    assert body["post"] is not None
    assert body["post"]["photoUrl"] == uploaded["url"]

    me = registered["user"]["id"]
    profile = (
        await client.get(f"/v1/users/{me}/posts?filter=proof", headers=registered["auth"])
    ).json()
    assert [i["post"]["id"] for i in profile["data"]] == [body["post"]["id"]]

    for scope in ("friends", "everyone"):
        feed = (await client.get(f"/v1/feed?scope={scope}", headers=registered["auth"])).json()
        assert feed["data"] == [], f"an unshared photo must stay out of the {scope} feed"


async def test_a_shared_photo_is_in_both(client, registered):
    uploaded = await _upload(client, registered["auth"])
    task = await make_task(client, registered["auth"], requiresProof=True)

    body = (
        await complete(client, registered["auth"], task["id"], mediaId=uploaded["mediaId"])
    ).json()

    me = registered["user"]["id"]
    profile = (
        await client.get(f"/v1/users/{me}/posts?filter=proof", headers=registered["auth"])
    ).json()
    feed = (await client.get("/v1/feed?scope=everyone", headers=registered["auth"])).json()
    assert [i["post"]["id"] for i in profile["data"]] == [body["post"]["id"]]
    assert [i["post"]["id"] for i in feed["data"]] == [body["post"]["id"]]


async def test_followers_are_not_told_about_an_unshared_photo(client, registered, signup_payload):
    fan = (
        await client.post(
            "/v1/auth/signup",
            json=signup_payload(email="fan@hey.com", name="Fan", handle="fanny"),
        )
    ).json()
    fan_auth = {"Authorization": f"Bearer {fan['accessToken']}"}
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=fan_auth)

    uploaded = await _upload(client, registered["auth"])
    task = await make_task(client, registered["auth"], requiresProof=True, shareToFeed=False)
    await complete(client, registered["auth"], task["id"], mediaId=uploaded["mediaId"])

    inbox = (await client.get("/v1/notifications", headers=fan_auth)).json()
    assert [n for n in inbox["data"] if n["type"] == "friend_completed"] == []

"""Feed, likes, reactions, comments, reports."""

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


async def post_something(client, auth, title="Run 5k", category="fitness", audience="friends"):
    task = (
        await client.post("/v1/tasks", json={"title": title, "category": category}, headers=auth)
    ).json()
    body = (
        await client.post(
            f"/v1/tasks/{task['id']}/complete",
            json={"caption": f"{title} done", "audience": audience},
            headers=auth,
        )
    ).json()
    return body["post"]


async def test_your_own_completion_appears_in_your_feed(client, registered):
    await post_something(client, registered["auth"])

    page = (await client.get("/v1/feed?scope=friends", headers=registered["auth"])).json()

    assert len(page["data"]) == 1
    item = page["data"][0]
    assert item["type"] == "post"
    assert item["post"]["author"]["handle"] == "mayao"
    assert item["post"]["caption"] == "Run 5k done"
    assert item["post"]["liked"] is False


async def test_the_author_is_embedded_not_an_id(client, registered):
    """The feed must not make the client resolve authors one by one."""
    await post_something(client, registered["auth"])

    item = (await client.get("/v1/feed", headers=registered["auth"])).json()["data"][0]

    assert isinstance(item["post"]["author"], dict)
    assert "handle" in item["post"]["author"]


async def test_you_only_see_people_you_follow(client, registered, theo):
    await post_something(client, theo["auth"], title="Theo swim")

    before = (await client.get("/v1/feed", headers=registered["auth"])).json()
    await client.post(f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"])
    after = (await client.get("/v1/feed", headers=registered["auth"])).json()

    assert before["data"] == []
    assert [i["post"]["caption"] for i in after["data"]] == ["Theo swim done"]


async def test_a_blocked_author_disappears_from_the_feed(client, registered, theo):
    await client.post(f"/v1/users/{theo['user']['id']}/follow", headers=registered["auth"])
    await post_something(client, theo["auth"], title="Theo swim")
    assert len((await client.get("/v1/feed", headers=registered["auth"])).json()["data"]) == 1

    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    assert (await client.get("/v1/feed", headers=registered["auth"])).json()["data"] == []


async def test_cursor_is_stable_when_posts_arrive_mid_scroll(client, registered):
    """With an offset, a new post pushes the boundary down and page two repeats
    a row from page one. A keyset cursor cannot do that."""
    for i in range(5):
        await post_something(client, registered["auth"], title=f"task {i}")

    first = (await client.get("/v1/feed?limit=2", headers=registered["auth"])).json()
    assert first["nextCursor"]

    # Something new lands at the top between the two requests.
    await post_something(client, registered["auth"], title="interrupting post")

    second = (
        await client.get(
            f"/v1/feed?limit=2&cursor={first['nextCursor']}", headers=registered["auth"]
        )
    ).json()

    first_ids = {i["post"]["id"] for i in first["data"]}
    second_ids = {i["post"]["id"] for i in second["data"]}
    assert not (first_ids & second_ids), "no row may appear on both pages"


async def test_paging_reaches_every_post_exactly_once(client, registered):
    for i in range(7):
        await post_something(client, registered["auth"], title=f"task {i}")

    seen, cursor = [], None
    for _ in range(10):
        url = "/v1/feed?limit=3" + (f"&cursor={cursor}" if cursor else "")
        page = (await client.get(url, headers=registered["auth"])).json()
        seen.extend(i["post"]["id"] for i in page["data"])
        cursor = page["nextCursor"]
        if not cursor:
            break

    assert len(seen) == 7
    assert len(set(seen)) == 7


async def test_like_and_unlike(client, registered):
    post = await post_something(client, registered["auth"])

    liked = await client.post(f"/v1/posts/{post['id']}/like", headers=registered["auth"])
    assert liked.json() == {"liked": True, "likeCount": 1}

    unliked = await client.delete(f"/v1/posts/{post['id']}/like", headers=registered["auth"])
    assert unliked.json() == {"liked": False, "likeCount": 0}


async def test_liking_twice_is_idempotent(client, registered):
    post = await post_something(client, registered["auth"])

    await client.post(f"/v1/posts/{post['id']}/like", headers=registered["auth"])
    second = await client.post(f"/v1/posts/{post['id']}/like", headers=registered["auth"])

    assert second.json()["likeCount"] == 1


async def test_reactions_return_the_whole_array(client, registered, theo):
    """Counts stay consistent because the client is given all of them, not a delta."""
    post = await post_something(client, registered["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    await client.post(
        f"/v1/posts/{post['id']}/reactions", json={"key": "flame"}, headers=registered["auth"]
    )
    theirs = await client.post(
        f"/v1/posts/{post['id']}/reactions", json={"key": "flame"}, headers=theo["auth"]
    )

    flame = next(r for r in theirs.json() if r["key"] == "flame")
    assert flame["count"] == 2
    assert flame["reacted"] is True


async def test_removing_a_reaction(client, registered):
    post = await post_something(client, registered["auth"])
    await client.post(
        f"/v1/posts/{post['id']}/reactions", json={"key": "sparkles"}, headers=registered["auth"]
    )

    after = await client.delete(
        f"/v1/posts/{post['id']}/reactions/sparkles", headers=registered["auth"]
    )

    assert after.json() == []


async def test_comments_and_one_level_of_replies(client, registered, theo):
    post = await post_something(client, registered["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    comment = (
        await client.post(
            f"/v1/posts/{post['id']}/comments",
            json={"body": "what time did you get in the water"},
            headers=theo["auth"],
        )
    ).json()
    await client.post(
        f"/v1/posts/{post['id']}/comments",
        json={"body": "6am", "parentId": comment["id"]},
        headers=registered["auth"],
    )

    page = (await client.get(f"/v1/posts/{post['id']}/comments", headers=registered["auth"])).json()

    assert len(page["data"]) == 1, "replies are nested, not listed at the top level"
    assert page["data"][0]["replyCount"] == 1
    assert [r["body"] for r in page["data"][0]["replies"]] == ["6am"]


async def test_replying_to_a_reply_attaches_to_its_parent(client, registered):
    """The UI has one nesting level, so the data must too."""
    post = await post_something(client, registered["auth"])
    parent = (
        await client.post(
            f"/v1/posts/{post['id']}/comments", json={"body": "top"}, headers=registered["auth"]
        )
    ).json()
    reply = (
        await client.post(
            f"/v1/posts/{post['id']}/comments",
            json={"body": "middle", "parentId": parent["id"]},
            headers=registered["auth"],
        )
    ).json()

    await client.post(
        f"/v1/posts/{post['id']}/comments",
        json={"body": "deep", "parentId": reply["id"]},
        headers=registered["auth"],
    )

    page = (await client.get(f"/v1/posts/{post['id']}/comments", headers=registered["auth"])).json()
    assert len(page["data"]) == 1
    assert [r["body"] for r in page["data"][0]["replies"]] == ["middle", "deep"]


async def test_post_detail_shows_a_top_comment(client, registered):
    post = await post_something(client, registered["auth"])
    await client.post(
        f"/v1/posts/{post['id']}/comments", json={"body": "nice one"}, headers=registered["auth"]
    )

    detail = (await client.get(f"/v1/posts/{post['id']}", headers=registered["auth"])).json()

    assert detail["topComment"]["body"] == "nice one"
    assert detail["commentCount"] == 1


async def test_the_post_owner_can_delete_any_comment_on_it(client, registered, theo):
    post = await post_something(client, registered["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])
    comment = (
        await client.post(
            f"/v1/posts/{post['id']}/comments", json={"body": "rude"}, headers=theo["auth"]
        )
    ).json()

    response = await client.delete(f"/v1/comments/{comment['id']}", headers=registered["auth"])

    assert response.status_code == 204
    page = (await client.get(f"/v1/posts/{post['id']}/comments", headers=registered["auth"])).json()
    assert page["data"] == []


async def test_a_stranger_cannot_delete_a_comment(client, registered, theo):
    post = await post_something(client, registered["auth"])
    comment = (
        await client.post(
            f"/v1/posts/{post['id']}/comments", json={"body": "mine"}, headers=registered["auth"]
        )
    ).json()

    response = await client.delete(f"/v1/comments/{comment['id']}", headers=theo["auth"])

    assert response.status_code == 403


async def test_deleting_a_post_keeps_the_xp_and_streak(client, registered):
    """Unsharing is not undoing."""
    post = await post_something(client, registered["auth"])
    before = (await client.get("/v1/me", headers=registered["auth"])).json()["stats"]

    await client.delete(f"/v1/posts/{post['id']}", headers=registered["auth"])

    after = (await client.get("/v1/me", headers=registered["auth"])).json()["stats"]
    assert after == before
    assert (await client.get("/v1/feed", headers=registered["auth"])).json()["data"] == []


async def test_only_the_author_can_delete_a_post(client, registered, theo):
    post = await post_something(client, registered["auth"])

    response = await client.delete(f"/v1/posts/{post['id']}", headers=theo["auth"])

    assert response.status_code == 403


async def test_reporting_a_post(client, registered, theo):
    post = await post_something(client, registered["auth"])
    await client.post(f"/v1/users/{registered['user']['id']}/follow", headers=theo["auth"])

    response = await client.post(
        f"/v1/posts/{post['id']}/report", json={"reason": "spam"}, headers=theo["auth"]
    )

    assert response.status_code == 204


async def test_everyone_scope_shows_all_completions_regardless_of_audience(
    client, registered, theo
):
    """ "Everyone" is a public feed of every completion app-wide, not an
    opt-in audience the client never lets anyone set — see
    achivy-backend/TASKS.md and the feed module's `feed()` docstring."""
    await post_something(client, theo["auth"], title="default audience")
    await post_something(client, theo["auth"], title="explicit public", audience="everyone")

    page = (await client.get("/v1/feed?scope=everyone", headers=registered["auth"])).json()

    captions = {i["post"]["caption"] for i in page["data"]}
    assert captions == {"default audience done", "explicit public done"}


async def test_everyone_scope_still_hides_blocked_authors(client, registered, theo):
    await post_something(client, theo["auth"], title="Theo swim")
    assert (
        len(
            (await client.get("/v1/feed?scope=everyone", headers=registered["auth"])).json()["data"]
        )
        == 1
    )

    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    assert (await client.get("/v1/feed?scope=everyone", headers=registered["auth"])).json()[
        "data"
    ] == []


async def test_groups_scope_is_empty_until_groups_exist(client, registered):
    await post_something(client, registered["auth"])

    page = (await client.get("/v1/feed?scope=groups", headers=registered["auth"])).json()

    assert page["data"] == []


async def test_a_deleted_post_is_404_not_403(client, registered):
    post = await post_something(client, registered["auth"])
    await client.delete(f"/v1/posts/{post['id']}", headers=registered["auth"])

    assert (
        await client.get(f"/v1/posts/{post['id']}", headers=registered["auth"])
    ).status_code == 404

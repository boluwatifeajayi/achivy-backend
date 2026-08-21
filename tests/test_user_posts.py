"""GET /users/{id}/posts — the paginated gallery behind the profile's proof grid.

The profile only ever returned `recentProof`, capped at three thumbnails, and
nothing could ask for the fourth. These cover the endpoint that can.
"""

import io

import pytest
from PIL import Image


def photo(size=(800, 600)) -> bytes:
    image = Image.new("RGB", size, (200, 60, 40))
    for x in range(0, size[0], 40):
        for y in range(0, size[1], 40):
            image.putpixel((x, y), (20, 90, 220))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


@pytest.fixture
async def theo(client, signup_payload):
    body = (
        await client.post(
            "/v1/auth/signup",
            json=signup_payload(email="theo@hey.com", name="Theo Alvarez", handle="theo"),
        )
    ).json()
    return {"user": body["user"], "auth": {"Authorization": f"Bearer {body['accessToken']}"}}


async def post_with_photo(client, auth, title):
    uploaded = (
        await client.post(
            "/v1/media/proof", files={"file": ("proof.jpg", photo(), "image/jpeg")}, headers=auth
        )
    ).json()
    task = (
        await client.post("/v1/tasks", json={"title": title, "category": "fitness"}, headers=auth)
    ).json()
    body = (
        await client.post(
            f"/v1/tasks/{task['id']}/complete",
            json={"mediaId": uploaded["mediaId"], "caption": title},
            headers=auth,
        )
    ).json()
    return body["post"]


async def post_without_photo(client, auth, title):
    task = (
        await client.post("/v1/tasks", json={"title": title, "category": "life"}, headers=auth)
    ).json()
    body = (
        await client.post(f"/v1/tasks/{task['id']}/complete", json={"caption": title}, headers=auth)
    ).json()
    return body["post"]


async def test_returns_more_than_the_profile_preview(client, registered):
    """The bug, directly: a fifth photo exists and used to be unreachable."""
    for index in range(5):
        await post_with_photo(client, registered["auth"], f"Swim {index}")

    me = registered["user"]["id"]
    preview = (await client.get(f"/v1/users/{me}", headers=registered["auth"])).json()
    page = (
        await client.get(f"/v1/users/{me}/posts?filter=proof", headers=registered["auth"])
    ).json()

    assert len(preview["recentProof"]) == 3
    assert len(page["data"]) == 5


async def test_proof_filter_excludes_posts_without_a_photo(client, registered):
    await post_with_photo(client, registered["auth"], "With photo")
    await post_without_photo(client, registered["auth"], "No photo")

    me = registered["user"]["id"]
    proof = (
        await client.get(f"/v1/users/{me}/posts?filter=proof", headers=registered["auth"])
    ).json()
    everything = (
        await client.get(f"/v1/users/{me}/posts?filter=all", headers=registered["auth"])
    ).json()

    assert [item["post"]["caption"] for item in proof["data"]] == ["With photo"]
    assert len(everything["data"]) == 2


async def test_paging_walks_the_whole_gallery_without_repeats(client, registered):
    for index in range(5):
        await post_with_photo(client, registered["auth"], f"Swim {index}")

    me, auth = registered["user"]["id"], registered["auth"]
    seen, cursor, requests = [], None, 0

    while True:
        query = f"/v1/users/{me}/posts?filter=proof&limit=2"
        if cursor:
            query += f"&cursor={cursor}"
        page = (await client.get(query, headers=auth)).json()
        seen.extend(item["post"]["id"] for item in page["data"])
        cursor = page["nextCursor"]
        requests += 1
        if cursor is None or requests > 10:
            break

    assert len(seen) == 5
    assert len(set(seen)) == 5, "a post came back on two different pages"
    assert cursor is None, "the cursor never ran out"


async def test_newest_first(client, registered):
    for index in range(3):
        await post_with_photo(client, registered["auth"], f"Swim {index}")

    me = registered["user"]["id"]
    page = (
        await client.get(f"/v1/users/{me}/posts?filter=proof", headers=registered["auth"])
    ).json()

    assert [item["post"]["caption"] for item in page["data"]] == ["Swim 2", "Swim 1", "Swim 0"]


async def test_items_carry_the_same_shape_as_the_feed(client, registered):
    """The grid opens the feed's viewer, which needs a whole post."""
    await post_with_photo(client, registered["auth"], "Swim")

    me = registered["user"]["id"]
    item = (
        await client.get(f"/v1/users/{me}/posts?filter=proof", headers=registered["auth"])
    ).json()["data"][0]

    assert item["type"] == "post"
    assert item["post"]["author"]["handle"] == "mayao"
    assert item["post"]["liked"] is False
    assert item["post"]["likeCount"] == 0
    assert item["post"]["photoUrl"] is not None


async def test_someone_elses_gallery_is_readable(client, registered, theo):
    await post_with_photo(client, theo["auth"], "Theo swim")

    page = (
        await client.get(
            f"/v1/users/{theo['user']['id']}/posts?filter=proof", headers=registered["auth"]
        )
    ).json()

    assert [item["post"]["caption"] for item in page["data"]] == ["Theo swim"]


async def test_a_blocked_person_has_no_gallery(client, registered, theo):
    """404 rather than an empty list — the same answer their profile gives."""
    await post_with_photo(client, theo["auth"], "Theo swim")
    await client.post(f"/v1/users/{theo['user']['id']}/block", headers=registered["auth"])

    response = await client.get(
        f"/v1/users/{theo['user']['id']}/posts?filter=proof", headers=registered["auth"]
    )

    assert response.status_code == 404
    assert (
        await client.get(f"/v1/users/{theo['user']['id']}", headers=registered["auth"])
    ).status_code == 404


async def test_an_unknown_user_is_a_404(client, registered):
    response = await client.get("/v1/users/nobody/posts", headers=registered["auth"])
    assert response.status_code == 404


async def test_requires_a_token(client, registered):
    assert (await client.get(f"/v1/users/{registered['user']['id']}/posts")).status_code == 401


async def test_an_empty_gallery_ends_immediately(client, registered, theo):
    """No photos means no cursor — the grid has to be able to tell "that's all"
    from "there is more"."""
    page = (
        await client.get(
            f"/v1/users/{theo['user']['id']}/posts?filter=proof", headers=registered["auth"]
        )
    ).json()

    assert page["data"] == []
    assert page["nextCursor"] is None

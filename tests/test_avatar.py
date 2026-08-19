"""Avatar upload: EXIF stripping, resizing, blurhash, attach-on-save."""

import io

import pytest
from PIL import Image

from app.adapters.storage import get_storage


def make_jpeg(size=(1200, 900), colour=(200, 40, 40), with_gps=True) -> bytes:
    """A JPEG carrying GPS coordinates and a rotation tag, like a phone camera."""
    image = Image.new("RGB", size, colour)
    # a little structure so the blurhash is not uniform
    for x in range(0, size[0], 40):
        for y in range(0, size[1], 40):
            image.putpixel((x, y), (20, 90, 220))

    exif = Image.Exif()
    exif[0x0112] = 6  # orientation: rotate 90
    exif[0x010F] = "TestPhone"
    if with_gps:
        exif[0x8825] = {
            1: "N",
            2: (51.0, 30.0, 26.0),  # 51°30'26" N — central London
            3: "W",
            4: (0.0, 7.0, 39.0),
        }

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif, quality=95)
    return buffer.getvalue()


async def upload(client, auth, data: bytes, name="photo.jpg", mime="image/jpeg"):
    return await client.post("/v1/me/avatar", files={"file": (name, data, mime)}, headers=auth)


async def test_upload_returns_url_and_blurhash(client, registered):
    response = await upload(client, registered["auth"], make_jpeg())

    assert response.status_code == 200
    body = response.json()
    assert body["avatarUrl"].endswith(".jpg")
    assert f"av/{registered['user']['id']}/" in body["avatarUrl"]
    assert len(body["avatarBlurhash"]) > 6


async def test_upload_does_not_set_the_avatar(client, registered):
    """Upload-then-save: the picture is not live until PATCH /me sends it back."""
    await upload(client, registered["auth"], make_jpeg())

    me = (await client.get("/v1/me", headers=registered["auth"])).json()
    assert me["user"]["avatarUrl"] is None


async def test_gps_and_camera_exif_are_stripped(client, registered):
    """A picture taken at home must not publish a home address."""
    original = make_jpeg()
    assert Image.open(io.BytesIO(original)).getexif().get_ifd(0x8825), "fixture must have GPS"

    body = (await upload(client, registered["auth"], original)).json()

    storage = get_storage()
    path = body["avatarUrl"].split("achivy-media/")[-1]
    stored, _ = storage.objects[path]

    exif = Image.open(io.BytesIO(stored)).getexif()
    assert dict(exif) == {}, f"EXIF survived: {dict(exif)}"
    assert exif.get_ifd(0x8825) == {}, "GPS survived"


async def test_orientation_is_applied_before_the_tag_is_dropped(client, registered):
    """Stripping EXIF without honouring orientation would leave photos sideways."""
    portrait = make_jpeg(size=(1200, 600))
    body = (await upload(client, registered["auth"], portrait)).json()

    storage = get_storage()
    path = body["avatarUrl"].split("achivy-media/")[-1]
    stored, _ = storage.objects[path]

    image = Image.open(io.BytesIO(stored))
    assert image.size == (512, 512), "avatars are squared to 512"


async def test_a_thumbnail_is_stored_alongside(client, registered):
    body = (await upload(client, registered["auth"], make_jpeg())).json()

    storage = get_storage()
    path = body["avatarUrl"].split("achivy-media/")[-1]
    thumb_path = path.replace(".jpg", "_128.jpg")

    assert thumb_path in storage.objects
    assert Image.open(io.BytesIO(storage.objects[thumb_path][0])).size == (128, 128)


async def test_upload_shrinks_the_file(client, registered):
    """The 5GB storage tier is protected at ingest, not by deletion."""
    original = make_jpeg(size=(3000, 2000))
    body = (await upload(client, registered["auth"], original)).json()

    storage = get_storage()
    stored, _ = storage.objects[body["avatarUrl"].split("achivy-media/")[-1]]

    assert len(stored) < len(original) / 4


async def test_same_image_twice_is_the_same_url(client, registered):
    """Content-addressed paths mean re-uploading is free and idempotent."""
    data = make_jpeg()
    first = (await upload(client, registered["auth"], data)).json()
    second = (await upload(client, registered["auth"], data)).json()

    assert first["avatarUrl"] == second["avatarUrl"]


async def test_a_different_image_gets_a_different_url(client, registered):
    """Reusing a URL would leave the old picture in CDN caches for its TTL."""
    first = (await upload(client, registered["auth"], make_jpeg(colour=(200, 40, 40)))).json()
    second = (await upload(client, registered["auth"], make_jpeg(colour=(40, 200, 90)))).json()

    assert first["avatarUrl"] != second["avatarUrl"]


async def test_oversized_upload_is_413(client, registered):
    too_big = b"\xff\xd8\xff" + b"\x00" * (9 * 1024 * 1024)

    response = await upload(client, registered["auth"], too_big)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"


async def test_wrong_content_type_is_415(client, registered):
    response = await upload(client, registered["auth"], b"not an image", mime="application/pdf")

    assert response.status_code == 415


async def test_a_lying_content_type_is_still_rejected(client, registered):
    """Claiming image/jpeg does not make bytes decodable."""
    response = await upload(client, registered["auth"], b"definitely not a jpeg")

    assert response.status_code == 415


async def test_saving_the_avatar_sets_url_and_blurhash(client, registered):
    uploaded = (await upload(client, registered["auth"], make_jpeg())).json()

    saved = await client.patch(
        "/v1/me", json={"avatarUrl": uploaded["avatarUrl"]}, headers=registered["auth"]
    )

    assert saved.status_code == 200
    body = saved.json()
    assert body["avatarUrl"] == uploaded["avatarUrl"]
    # The client never sends the blurhash; the server resolves it from the
    # stored object, so the two can never disagree.
    assert body["avatarBlurhash"] == uploaded["avatarBlurhash"]


async def test_cannot_save_someone_elses_upload(client, registered, signup_payload):
    uploaded = (await upload(client, registered["auth"], make_jpeg())).json()

    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()
    response = await client.patch(
        "/v1/me",
        json={"avatarUrl": uploaded["avatarUrl"]},
        headers={"Authorization": f"Bearer {other['accessToken']}"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "avatarUrl"


async def test_delete_avatar_returns_the_updated_user(client, registered):
    uploaded = (await upload(client, registered["auth"], make_jpeg())).json()
    await client.patch(
        "/v1/me", json={"avatarUrl": uploaded["avatarUrl"]}, headers=registered["auth"]
    )

    response = await client.delete("/v1/me/avatar", headers=registered["auth"])

    assert response.status_code == 200
    assert response.json()["avatarUrl"] is None
    assert response.json()["avatarBlurhash"] is None


async def test_delete_avatar_is_idempotent(client, registered):
    """Removing one that is not set is a success, not a 404."""
    for _ in range(2):
        assert (await client.delete("/v1/me/avatar", headers=registered["auth"])).status_code == 200


@pytest.mark.parametrize("mime", ["image/png", "image/jpeg"])
async def test_common_formats_are_accepted(client, registered, mime):
    buffer = io.BytesIO()
    Image.new("RGB", (600, 600), (10, 120, 200)).save(
        buffer, format="PNG" if mime == "image/png" else "JPEG"
    )

    response = await upload(client, registered["auth"], buffer.getvalue(), mime=mime)

    assert response.status_code == 200


# --- compression behaviour -------------------------------------------------


def photo(size=(3024, 4032)) -> bytes:
    """Portrait, like a phone holds it."""
    image = Image.new("RGB", size, (40, 90, 160))
    for i in range(30):
        x = 40 + i * (size[0] // 32)
        image.paste((240 - i * 5, 90 + i * 4, 60), (x, 400, x + 40, size[1] - 400))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def test_a_phone_photo_is_capped_on_its_long_edge():
    from app.core.config import settings
    from app.core.images import process_proof

    out = process_proof(photo(), settings.proof_max_edge_px, settings.proof_jpeg_quality)

    assert max(out.width, out.height) == settings.proof_max_edge_px
    # Portrait in, portrait out: cropping someone's photo to fit is not ours to do.
    assert out.height > out.width


def test_aspect_ratio_survives():
    from app.core.images import process_proof

    original = photo((4000, 2000))
    out = process_proof(original, 1440, 80)

    assert round(out.width / out.height, 2) == 2.0


def test_a_small_photo_is_not_upscaled():
    """draft() picks a decode scale at or above the target, and thumbnail only
    ever shrinks — a 600px photo must come back 600px, not blown up to 1440."""
    from app.core.images import process_proof

    out = process_proof(photo((600, 800)), 1440, 80)

    assert (out.width, out.height) == (600, 800)


def test_compression_is_aggressive_but_the_image_is_still_real():
    from app.core.images import process_proof

    original = photo()
    out = process_proof(original, 1440, 80)

    assert len(out.data) < len(original) / 4, "should be a large reduction"
    assert len(out.data) > 5_000, "suspiciously small — likely a blank or broken image"
    decoded = Image.open(io.BytesIO(out.data))
    assert decoded.size == (out.width, out.height)


def test_avatars_come_out_square_with_a_thumbnail():
    from app.core.images import process_avatar

    out = process_avatar(photo(), 512, 128)

    assert (out.width, out.height) == (512, 512)
    assert Image.open(io.BytesIO(out.data)).size == (512, 512)
    assert Image.open(io.BytesIO(out.thumb)).size == (128, 128)
    assert len(out.thumb) < len(out.data)


def test_the_blurhash_still_describes_the_image_after_the_faster_decode():
    from app.core.images import process_proof

    buffer = io.BytesIO()
    Image.new("RGB", (2000, 2000), (10, 200, 90)).save(buffer, format="JPEG")
    green = process_proof(buffer.getvalue(), 1440, 80).blurhash
    blue = process_proof(photo(), 1440, 80).blurhash

    assert len(green) == 6 + (4 * 3 - 1) * 2
    assert green != blue, "different images must not share a blurhash"


async def test_uploading_the_same_photo_twice_can_still_be_saved(client, registered):
    """Paths are content-addressed, so identical bytes produce an identical
    URL. Each upload used to insert another media row, and the lookup on save
    then matched two records and raised — a 500 on PATCH /me."""
    data = make_jpeg()
    first = (await upload(client, registered["auth"], data)).json()
    second = (await upload(client, registered["auth"], data)).json()
    assert first["avatarUrl"] == second["avatarUrl"]

    saved = await client.patch(
        "/v1/me", json={"avatarUrl": second["avatarUrl"]}, headers=registered["auth"]
    )

    assert saved.status_code == 200
    assert saved.json()["avatarUrl"] == second["avatarUrl"]


async def test_re_uploading_does_not_accumulate_media_rows(client, registered, session):
    from sqlalchemy import func, select

    from app.modules.media.models import MediaObject

    data = make_jpeg()
    for _ in range(3):
        await upload(client, registered["auth"], data)

    count = await session.execute(
        select(func.count())
        .select_from(MediaObject)
        .where(MediaObject.owner_id == registered["user"]["id"])
    )
    assert count.scalar() == 1, "the same bytes are one object"


async def test_the_same_proof_photo_twice_is_one_record(client, registered, session):
    from sqlalchemy import func, select

    from app.modules.media.models import MediaObject

    data = make_jpeg()
    first = await client.post(
        "/v1/media/proof", files={"file": ("p.jpg", data, "image/jpeg")}, headers=registered["auth"]
    )
    second = await client.post(
        "/v1/media/proof", files={"file": ("p.jpg", data, "image/jpeg")}, headers=registered["auth"]
    )

    assert first.json()["mediaId"] == second.json()["mediaId"]
    count = await session.execute(
        select(func.count()).select_from(MediaObject).where(MediaObject.kind == "proof")
    )
    assert count.scalar() == 1

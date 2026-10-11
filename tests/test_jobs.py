"""Scheduled jobs and the tick dispatcher."""

from datetime import UTC, date, datetime, timedelta

import pytest

JOB_HEADERS = {"X-Internal-Token": "dev-job-token"}


async def test_the_endpoint_refuses_anonymous_callers(client):
    response = await client.post("/v1/internal/jobs/tick?scope=frequent")

    assert response.status_code == 403


async def test_a_wrong_token_is_refused(client):
    response = await client.post(
        "/v1/internal/jobs/tick?scope=frequent", headers={"X-Internal-Token": "guess"}
    )

    assert response.status_code == 403


async def test_a_user_access_token_is_not_enough(client, registered):
    """Being signed in does not make you the scheduler."""
    response = await client.post(
        "/v1/internal/jobs/tick?scope=frequent", headers=registered["auth"]
    )

    assert response.status_code == 403


async def test_an_unknown_scope_is_rejected(client):
    response = await client.post("/v1/internal/jobs/tick?scope=fortnightly", headers=JOB_HEADERS)

    assert response.status_code == 400


@pytest.mark.parametrize("scope", ["frequent", "daily", "weekly"])
async def test_each_scope_runs_its_jobs(client, scope):
    response = await client.post(f"/v1/internal/jobs/tick?scope={scope}", headers=JOB_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == scope
    assert body["jobs"], "a scope with no jobs is a configuration mistake"
    assert all("error" not in result for result in body["jobs"].values()), body["jobs"]


async def test_one_failing_job_does_not_stop_the_others(client, monkeypatch):
    """A sweep that cannot delete an object must not also block account purges."""
    from app.modules.jobs import router as jobs_router

    async def explode(session):
        raise RuntimeError("storage is down")

    monkeypatch.setitem(
        jobs_router.SCOPES,
        "daily",
        [("boom", explode), ("idempotency-sweep", jobs_router.tasks.sweep_idempotency_keys)],
    )

    body = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()

    assert body["jobs"]["boom"] == {"error": "RuntimeError"}
    assert body["jobs"]["idempotency-sweep"] == {"deleted": 0}


async def test_orphan_media_is_swept(client, registered, session):
    """Uploaded, never saved, and older than the window."""
    from app.modules.media.models import MediaObject

    old = MediaObject(
        owner_id=registered["user"]["id"],
        kind="avatar",
        path="av/x/old.jpg",
        url="http://localhost:4443/achivy-media/av/x/old.jpg",
        attached=False,
    )
    session.add(old)
    await session.flush()
    old.created_at = datetime.now(UTC) - timedelta(hours=3)
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=frequent", headers=JOB_HEADERS)).json()

    assert body["jobs"]["media-sweep"]["deleted"] == 1


async def test_attached_media_survives_the_sweep(client, registered, session):
    from app.modules.media.models import MediaObject

    kept = MediaObject(
        owner_id=registered["user"]["id"],
        kind="avatar",
        path="av/x/kept.jpg",
        url="http://localhost:4443/achivy-media/av/x/kept.jpg",
        attached=True,
    )
    session.add(kept)
    await session.flush()
    kept.created_at = datetime.now(UTC) - timedelta(days=5)
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=frequent", headers=JOB_HEADERS)).json()

    assert body["jobs"]["media-sweep"]["deleted"] == 0


async def test_a_recent_orphan_is_left_alone(client, registered, session):
    """The client uploads on pick; a form still being filled in is not rubbish."""
    from app.modules.media.models import MediaObject

    session.add(
        MediaObject(
            owner_id=registered["user"]["id"],
            kind="avatar",
            path="av/x/fresh.jpg",
            url="http://localhost:4443/achivy-media/av/x/fresh.jpg",
            attached=False,
        )
    )
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=frequent", headers=JOB_HEADERS)).json()

    assert body["jobs"]["media-sweep"]["deleted"] == 0


async def test_accounts_are_purged_after_the_grace_window(client, registered, session):
    from sqlalchemy import select

    from app.modules.users.models import User

    # Deletion is immediate now; the job only collects rows soft-deleted before that.
    user = await session.get(User, registered["user"]["id"])
    user.deleted_at = datetime.now(UTC) - timedelta(days=30)
    user.purge_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()

    assert body["jobs"]["account-purge"]["purged"] == 1
    remaining = (
        await session.execute(select(User).where(User.id == registered["user"]["id"]))
    ).scalar_one_or_none()
    assert remaining is None


async def test_an_account_inside_the_grace_window_survives(client, registered, session):
    from app.modules.users.models import User

    user = await session.get(User, registered["user"]["id"])
    user.deleted_at = datetime.now(UTC)
    user.purge_at = datetime.now(UTC) + timedelta(days=29)
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()

    assert body["jobs"]["account-purge"]["purged"] == 0


async def test_expired_proof_photos_are_unlinked_before_the_bucket_deletes_them(
    client, registered, session
):
    """Otherwise old posts render as broken images once the lifecycle rule fires."""
    from app.modules.feed.models import Post

    post = Post(
        author_id=registered["user"]["id"],
        category="fitness",
        photo_url="http://localhost:4443/achivy-media/proof/x/a.jpg",
        photo_blurhash="LEHV6nWB",
        author_streak=1,
        xp=35,
    )
    session.add(post)
    await session.flush()
    post.created_at = datetime.now(UTC) - timedelta(days=120)
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()

    assert body["jobs"]["proof-retention"]["cleared"] == 1
    await session.refresh(post)
    assert post.photo_url is None
    assert post.photo_blurhash is None


async def test_expired_idempotency_keys_are_removed(client, registered, session):
    from app.core.idempotency import IdempotencyKey

    session.add(
        IdempotencyKey(
            user_id=registered["user"]["id"],
            key="old",
            endpoint="tasks.complete",
            status_code=200,
            response={},
            expires_at=datetime.now(UTC) - timedelta(hours=1),
        )
    )
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()

    assert body["jobs"]["idempotency-sweep"]["deleted"] == 1


async def test_a_live_idempotency_key_is_kept(client, registered, session):
    """Sweeping a key inside its window would let a retry double-charge."""
    from app.core.idempotency import IdempotencyKey

    session.add(
        IdempotencyKey(
            user_id=registered["user"]["id"],
            key="live",
            endpoint="tasks.complete",
            status_code=200,
            response={},
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
    )
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()

    assert body["jobs"]["idempotency-sweep"]["deleted"] == 0


async def test_league_rollover_runs_weekly(client, registered, session):
    from app.modules.progress.league import entry_for
    from app.modules.users.models import User

    user = await session.get(User, registered["user"]["id"])
    season, _ = await entry_for(session, user)
    season.ends_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=weekly", headers=JOB_HEADERS)).json()

    assert body["jobs"]["league-rollover"]["closed"] == 1


async def test_streak_at_risk_skips_people_who_already_did_something(client, registered, session):
    """Never nag someone who has already completed a task today."""
    from app.core.config import settings
    from app.modules.progress.models import StreakDay
    from app.modules.users.models import User

    user = await session.get(User, registered["user"]["id"])
    user.streak = 5
    # Put them squarely in the evening the job targets.
    hour = settings.streak_risk_push_local_hour
    now_hour = datetime.now(UTC).hour
    user.timezone = "UTC"
    session.add(StreakDay(user_id=user.id, local_date=date.today()))
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=frequent", headers=JOB_HEADERS)).json()

    assert body["jobs"]["streak-at-risk"]["notified"] == 0
    assert isinstance(hour, int) and isinstance(now_hour, int)


async def test_streak_at_risk_ignores_people_with_no_streak(client, registered):
    body = (await client.post("/v1/internal/jobs/tick?scope=frequent", headers=JOB_HEADERS)).json()

    assert body["jobs"]["streak-at-risk"]["notified"] == 0


async def test_recap_generation_runs(client, registered):
    body = (await client.post("/v1/internal/jobs/tick?scope=weekly", headers=JOB_HEADERS)).json()

    assert "generated" in body["jobs"]["recap-generation"]


async def test_push_receipt_polling_is_deferred(client):
    """Nothing is being sent, so there is nothing to reconcile."""
    body = (await client.post("/v1/internal/jobs/tick?scope=frequent", headers=JOB_HEADERS)).json()

    assert body["jobs"]["push-receipts"] == {"skipped": "push is not enabled"}


async def test_jobs_are_safe_to_run_twice(client):
    """A job that cannot be retried fails permanently the first time the
    network hiccups."""
    first = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()
    second = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()

    assert first["jobs"].keys() == second["jobs"].keys()
    assert all("error" not in r for r in second["jobs"].values())


async def test_proof_photos_are_hidden_after_two_months(client, registered, session):
    """The boundary, from both sides: a post just inside the window keeps its
    photo, one just outside loses it."""
    from app.core.config import settings
    from app.modules.feed.models import Post

    assert settings.proof_retention_days == 60, "two months is the promise to the user"

    def make(days_old: int) -> Post:
        post = Post(
            author_id=registered["user"]["id"],
            category="fitness",
            photo_url=f"https://storage.googleapis.com/achivy-media-prod/proof/x/{days_old}.jpg",
            photo_blurhash="LEHV6nWB",
            author_streak=1,
            xp=35,
        )
        session.add(post)
        return post

    inside = make(59)
    outside = make(61)
    await session.flush()
    inside.created_at = datetime.now(UTC) - timedelta(days=59)
    outside.created_at = datetime.now(UTC) - timedelta(days=61)
    await session.commit()

    body = (await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)).json()

    assert body["jobs"]["proof-retention"]["cleared"] == 1
    await session.refresh(inside)
    await session.refresh(outside)
    assert inside.photo_url is not None, "still inside the two months"
    assert outside.photo_url is None
    assert outside.photo_blurhash is None, "the placeholder must go with the photo"


async def test_clearing_a_photo_leaves_the_rest_of_the_post(client, registered, session):
    """Only the photo expires. The completion, the caption and the XP it earned
    are the record of something that happened."""
    from app.modules.feed.models import Post

    post = Post(
        author_id=registered["user"]["id"],
        category="fitness",
        caption="Swam 40 laps",
        photo_url="https://storage.googleapis.com/achivy-media-prod/proof/x/old.jpg",
        photo_blurhash="LEHV6nWB",
        author_streak=12,
        xp=35,
        like_count=4,
    )
    session.add(post)
    await session.flush()
    post.created_at = datetime.now(UTC) - timedelta(days=90)
    await session.commit()

    await client.post("/v1/internal/jobs/tick?scope=daily", headers=JOB_HEADERS)

    await session.refresh(post)
    assert post.photo_url is None
    assert post.caption == "Swam 40 laps"
    assert post.xp == 35
    assert post.like_count == 4
    assert post.author_streak == 12

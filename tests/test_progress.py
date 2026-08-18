"""Streaks screen, freezes, league and the weekly recap."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.core import gamification


def test_level_curve_is_monotonic_and_matches_the_mock():
    """The mock's own pair (level 6 at 1840 XP) fits no simple curve; what is
    checkable is that 1840 XP has 2500 as its next threshold."""
    assert gamification.xp_for_next_level(1840) == 2500
    levels = [gamification.level_for_xp(x) for x in (0, 249, 250, 749, 750, 1499, 1500, 2500)]
    assert levels == sorted(levels)
    assert levels[0] == 1


def test_promotion_and_relegation_boundaries():
    full = gamification.LEAGUE_SIZE
    assert gamification.promote_relegate(1, full) == "promoted"
    assert gamification.promote_relegate(5, full) == "promoted"
    assert gamification.promote_relegate(6, full) == "stayed"
    assert gamification.promote_relegate(20, full) == "stayed"
    assert gamification.promote_relegate(21, full) == "relegated"
    assert gamification.promote_relegate(25, full) == "relegated"


def test_a_small_league_relegates_nobody():
    """Relegating from a half-empty league would punish being early."""
    assert gamification.promote_relegate(6, 6) == "stayed"


def test_tier_names_climb():
    assert gamification.tier_name(0) == "Bronze III"
    assert gamification.tier_name(2) == "Bronze I"
    assert gamification.tier_name(3) == "Silver III"


async def complete(client, auth, title="Run 5k", category="fitness"):
    task = (
        await client.post("/v1/tasks", json={"title": title, "category": category}, headers=auth)
    ).json()
    return await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=auth)


async def test_streak_screen_returns_all_seven_days(client, registered):
    """Monday-first, so the client renders the grid without inventing dates."""
    response = await client.get("/v1/streak", headers=registered["auth"])

    assert response.status_code == 200
    body = response.json()
    assert len(body["week"]) == 7
    days = [date.fromisoformat(d["date"]) for d in body["week"]]
    assert days[0].weekday() == 0
    assert days == sorted(days)
    assert sum(1 for d in body["week"] if d["isToday"]) == 1


async def test_streak_screen_tracks_completions(client, registered):
    await complete(client, registered["auth"])

    body = (await client.get("/v1/streak", headers=registered["auth"])).json()

    assert body["current"] == 1
    assert body["xp"] == 35
    assert body["xpForNextLevel"] == 250
    assert [d for d in body["week"] if d["isToday"]][0]["done"] is True


async def test_ends_at_is_local_midnight(client, registered):
    await client.patch("/v1/me", json={"timezone": "Africa/Lagos"}, headers=registered["auth"])

    body = (await client.get("/v1/streak", headers=registered["auth"])).json()

    ends = datetime.fromisoformat(body["endsAt"])
    assert (ends.hour, ends.minute) == (0, 0)
    assert ends.utcoffset() == timedelta(hours=1)


async def test_freezes_start_at_zero_and_need_buying(client, registered, seeded_shop):
    body = (await client.get("/v1/streak", headers=registered["auth"])).json()
    assert body["freezesAvailable"] == 0

    response = await client.post("/v1/streak/freeze", headers=registered["auth"])
    assert response.status_code == 400, "you cannot arm what you do not own"


async def test_arming_a_freeze_spends_one(client, registered, session, seeded_shop):
    from app.modules.users.models import User

    user = await session.get(User, registered["user"]["id"])
    user.coins = 500
    await session.commit()
    await client.post(
        "/v1/shop/purchase", json={"key": "streak-freeze"}, headers=registered["auth"]
    )

    armed = await client.post("/v1/streak/freeze", headers=registered["auth"])

    assert armed.json()["freezesAvailable"] == 1
    shop = (await client.get("/v1/shop", headers=registered["auth"])).json()
    freeze = next(i for i in shop["items"] if i["key"] == "streak-freeze")
    assert freeze["owned"] == 0, "the item moved from inventory to armed"


async def test_an_armed_freeze_saves_a_missed_day(client, registered, session, seeded_shop):
    """The gap is bridged rather than the run reset."""
    from app.modules.progress.models import StreakDay, StreakFreeze
    from app.modules.progress.service import apply_freeze_for_missed_day
    from app.modules.users.models import User

    user = await session.get(User, registered["user"]["id"])
    yesterday = date.today() - timedelta(days=1)
    session.add(StreakDay(user_id=user.id, local_date=yesterday - timedelta(days=1)))
    session.add(StreakFreeze(user_id=user.id, armed_at=datetime.now(UTC)))
    user.streak = 1
    await session.commit()

    saved = await apply_freeze_for_missed_day(session, user, yesterday)
    await session.commit()

    assert saved is True
    body = await complete(client, registered["auth"])
    assert body.json()["streak"]["current"] == 3, "yesterday was bridged, today continues"


async def test_a_missed_day_without_a_freeze_resets(client, registered, session):
    from app.modules.progress.service import apply_freeze_for_missed_day
    from app.modules.users.models import User

    user = await session.get(User, registered["user"]["id"])

    saved = await apply_freeze_for_missed_day(session, user, date.today() - timedelta(days=1))

    assert saved is False


async def test_league_places_you_on_playing(client, registered):
    await complete(client, registered["auth"])

    body = (await client.get("/v1/league", headers=registered["auth"])).json()

    assert body["name"] == "Bronze III"
    assert body["promoteAbove"] == 5
    assert len(body["entries"]) == 1
    assert body["entries"][0]["xp"] == 35
    assert body["entries"][0]["rank"] == 1


async def test_league_sends_no_is_you(client, registered):
    """The client marks its own row by matching ids."""
    body = (await client.get("/v1/league", headers=registered["auth"])).json()

    assert "isYou" not in body["entries"][0]
    assert "isYou" not in body["entries"][0]["user"]


async def test_league_ranks_by_weekly_xp(client, registered, signup_payload):
    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()
    other_auth = {"Authorization": f"Bearer {other['accessToken']}"}

    await complete(client, registered["auth"], category="social")       # 15
    await complete(client, other_auth, title="a", category="fitness")   # 35
    await complete(client, other_auth, title="b", category="fitness")   # 35
    await client.get("/v1/league", headers=other_auth)

    board = (await client.get("/v1/league", headers=registered["auth"])).json()["entries"]

    assert [e["user"]["handle"] for e in board] == ["theo", "mayao"]
    assert [e["xp"] for e in board] == [70, 15]


async def test_private_accounts_keep_their_place_but_lose_their_name(
    client, registered, signup_payload
):
    """A leaderboard with holes in it is not a ranking."""
    other = (
        await client.post("/v1/auth/signup", json=signup_payload(email="t@hey.com", handle="theo"))
    ).json()
    other_auth = {"Authorization": f"Bearer {other['accessToken']}"}
    await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=other_auth
    )
    await complete(client, other_auth)
    await client.get("/v1/league", headers=other_auth)
    await complete(client, registered["auth"], category="social")

    board = (await client.get("/v1/league", headers=registered["auth"])).json()["entries"]

    hidden = board[0]
    assert hidden["xp"] == 35
    assert hidden["user"]["name"] == "Achiver"
    assert hidden["user"]["avatarUrl"] is None


async def test_you_still_see_your_own_name_when_private(client, registered):
    await client.patch(
        "/v1/me/settings", json={"privacy": {"privateAccount": True}}, headers=registered["auth"]
    )
    await complete(client, registered["auth"])

    board = (await client.get("/v1/league", headers=registered["auth"])).json()["entries"]

    assert board[0]["user"]["name"] == "Maya Okonjo"


async def test_rollover_promotes_and_pays(client, registered, session):
    from sqlalchemy import select

    from app.modules.progress.league import close_due_seasons, entry_for
    from app.modules.progress.models import LeagueEntry, LeagueSeason
    from app.modules.users.models import User

    await complete(client, registered["auth"])
    user = await session.get(User, registered["user"]["id"])
    season, _ = await entry_for(session, user)
    season.ends_at = datetime.now(UTC) - timedelta(minutes=1)
    coins_before = user.coins
    await session.commit()

    closed = await close_due_seasons(session)
    await session.commit()

    assert closed == 1
    entry = (
        await session.execute(select(LeagueEntry).where(LeagueEntry.user_id == user.id))
    ).scalar_one()
    assert entry.final_rank == 1
    assert entry.outcome == "promoted"
    await session.refresh(user)
    assert user.coins == coins_before + gamification.COINS_PER_LEAGUE_PROMOTION
    closed_season = await session.get(LeagueSeason, season.id)
    assert closed_season.closed_at is not None


async def test_recap_summarises_a_week(client, registered):
    for title in ("a", "b", "c"):
        await complete(client, registered["auth"], title=title)

    today = date.today()
    week = f"{today.isocalendar().year}-W{today.isocalendar().week:02d}"
    body = (await client.get(f"/v1/recap/weekly?week={week}", headers=registered["auth"])).json()

    assert body["tasksDone"] == 3
    assert body["xpEarned"] == 105
    assert len(body["dailyCounts"]) == 7
    assert sum(body["dailyCounts"]) == 3
    assert body["bestDay"] is not None


async def test_recap_rejects_a_malformed_week(client, registered):
    response = await client.get("/v1/recap/weekly?week=nonsense", headers=registered["auth"])

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "week"


async def test_an_empty_week_is_zeroes_not_an_error(client, registered):
    body = (await client.get("/v1/recap/weekly?week=2020-W01", headers=registered["auth"])).json()

    assert body["tasksDone"] == 0
    assert body["dailyCounts"] == [0] * 7
    assert body["isBestWeekEver"] is False


@pytest.fixture
async def seeded_shop(session):
    from app.modules.shop.models import ShopItem
    from app.seeds import SHOP_ITEMS

    for spec in SHOP_ITEMS:
        session.add(ShopItem(**spec))
    await session.commit()
    return [s["key"] for s in SHOP_ITEMS]

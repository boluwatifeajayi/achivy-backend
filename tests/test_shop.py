"""Shop catalogue, purchases and badges."""

import pytest


@pytest.fixture
async def shop(session):
    from app.modules.shop.models import ShopItem
    from app.seeds import SHOP_ITEMS

    for spec in SHOP_ITEMS:
        session.add(ShopItem(**spec))
    await session.commit()


@pytest.fixture
async def rich(client, registered, session):
    """A user with coins, without having to grind for them."""
    from app.modules.users.models import User

    user = await session.get(User, registered["user"]["id"])
    user.coins = 1000
    await session.commit()
    return registered


async def test_catalogue_renders_from_one_call(client, registered, shop):
    response = await client.get("/v1/shop", headers=registered["auth"])

    assert response.status_code == 200
    body = response.json()
    assert body["balance"] == 0
    freeze = next(i for i in body["items"] if i["key"] == "streak-freeze")
    assert freeze["price"] == 150
    assert freeze["owned"] == 0
    assert freeze["consumable"] is True


async def test_buying_debits_and_grants(client, rich, shop):
    response = await client.post(
        "/v1/shop/purchase", json={"key": "streak-freeze"}, headers=rich["auth"]
    )

    assert response.status_code == 200
    assert response.json() == {"balance": 850, "item": {"key": "streak-freeze", "owned": 1}}


async def test_consumables_stack(client, rich, shop):
    for expected in (1, 2, 3):
        body = (
            await client.post(
                "/v1/shop/purchase", json={"key": "streak-freeze"}, headers=rich["auth"]
            )
        ).json()
        assert body["item"]["owned"] == expected


async def test_a_permanent_item_cannot_be_bought_twice(client, rich, shop):
    await client.post("/v1/shop/purchase", json={"key": "gold-frame"}, headers=rich["auth"])

    second = await client.post(
        "/v1/shop/purchase", json={"key": "gold-frame"}, headers=rich["auth"]
    )

    assert second.status_code == 409
    assert second.json()["error"]["code"] == "already_owned"


async def test_too_expensive_says_how_short_you_are(client, registered, shop):
    """402 carries balance and price so the client can say how much is missing."""
    response = await client.post(
        "/v1/shop/purchase", json={"key": "gold-frame"}, headers=registered["auth"]
    )

    assert response.status_code == 402
    body = response.json()
    assert body["error"]["code"] == "insufficient_coins"
    assert body["balance"] == 0
    assert body["price"] == 300


async def test_a_failed_purchase_costs_nothing(client, registered, session, shop):
    from app.modules.users.models import User

    user = await session.get(User, registered["user"]["id"])
    user.coins = 100
    await session.commit()

    await client.post("/v1/shop/purchase", json={"key": "gold-frame"}, headers=registered["auth"])

    balance = (await client.get("/v1/shop", headers=registered["auth"])).json()["balance"]
    assert balance == 100


async def test_buying_an_unknown_item_is_404(client, rich, shop):
    response = await client.post(
        "/v1/shop/purchase", json={"key": "jetpack"}, headers=rich["auth"]
    )

    assert response.status_code == 404


async def test_a_replayed_purchase_charges_once(client, rich, shop):
    """The same flaky-connection case as task completion."""
    headers = {**rich["auth"], "Idempotency-Key": "buy-once"}

    first = await client.post("/v1/shop/purchase", json={"key": "streak-freeze"}, headers=headers)
    second = await client.post("/v1/shop/purchase", json={"key": "streak-freeze"}, headers=headers)

    assert first.json() == second.json()
    assert (await client.get("/v1/shop", headers=rich["auth"])).json()["balance"] == 850


async def test_spending_coins_shows_in_the_streak_screen(client, rich, shop):
    await client.post("/v1/shop/purchase", json={"key": "confetti"}, headers=rich["auth"])

    body = (await client.get("/v1/streak", headers=rich["auth"])).json()

    assert body["coins"] == 900


async def test_badges_list_earned_and_unearned(client, registered):
    response = await client.get("/v1/badges", headers=registered["auth"])

    assert response.status_code == 200
    badges = response.json()["badges"]
    assert {b["key"] for b in badges} >= {"first-step", "early-bird", "week-one"}
    assert all(b["earnedAt"] is None for b in badges)


async def test_unearned_badges_carry_progress_where_it_is_measurable(client, registered):
    badges = (await client.get("/v1/badges", headers=registered["auth"])).json()["badges"]

    week_one = next(b for b in badges if b["key"] == "week-one")
    early_bird = next(b for b in badges if b["key"] == "early-bird")

    assert week_one["progress"] == {"current": 0, "target": 7}
    # "Complete something before 7am" has no meaningful "3 to go".
    assert early_bird["progress"] is None


async def test_earning_a_badge_fills_it_in(client, registered):
    task = (
        await client.post(
            "/v1/tasks", json={"title": "Run", "category": "fitness"}, headers=registered["auth"]
        )
    ).json()
    await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"])

    badges = (await client.get("/v1/badges", headers=registered["auth"])).json()["badges"]

    first_step = next(b for b in badges if b["key"] == "first-step")
    assert first_step["earnedAt"] is not None
    assert first_step["progress"] is None, "an earned badge has no progress left"

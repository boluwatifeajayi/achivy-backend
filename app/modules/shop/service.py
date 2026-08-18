"""Shop catalogue, purchases and inventory."""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFound
from app.modules.shop.models import InventoryItem, Purchase, ShopItem, UserBadge
from app.modules.users.models import User

log = logging.getLogger(__name__)


class InsufficientCoins(AppError):
    status_code = 402
    code = "insufficient_coins"
    message = "You do not have enough coins for that."


class AlreadyOwned(AppError):
    status_code = 409
    code = "already_owned"
    message = "You already own that."


async def catalogue(session: AsyncSession, user: User) -> dict:
    """Balance and holdings alongside the items, so the screen renders from
    one call."""
    items = list(
        (
            await session.execute(select(ShopItem).order_by(ShopItem.position, ShopItem.key))
        ).scalars()
    )
    owned = {
        row.item_key: row.quantity
        for row in (
            await session.execute(select(InventoryItem).where(InventoryItem.user_id == user.id))
        ).scalars()
    }

    return {
        "balance": user.coins,
        "items": [
            {
                "key": item.key,
                "name": item.name,
                "description": item.description,
                "price": item.price,
                "owned": owned.get(item.key, 0),
                "consumable": item.consumable,
            }
            for item in items
        ],
    }


async def _inventory_row(session: AsyncSession, user_id: str, key: str) -> InventoryItem | None:
    result = await session.execute(
        select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.item_key == key)
    )
    return result.scalar_one_or_none()


async def purchase(session: AsyncSession, user: User, key: str) -> dict:
    """Check and debit inside one locked read.

    SELECT ... FOR UPDATE on the user row is what stops two concurrent taps
    from both passing the balance check and overdrawing.
    """
    item = await session.get(ShopItem, key)
    if item is None:
        raise NotFound("That item is not in the shop.")

    # populate_existing is load-bearing, not decoration. The authenticated
    # user is already in the session's identity map, loaded before this lock
    # was taken, and SQLAlchemy will hand back that stale instance rather than
    # the freshly locked row unless told otherwise. Without it the balance
    # check reads a pre-lock value and concurrent purchases overdraw.
    locked = (
        await session.execute(
            select(User)
            .where(User.id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()

    row = await _inventory_row(session, user.id, key)
    if not item.consumable and row is not None and row.quantity > 0:
        raise AlreadyOwned()

    if locked.coins < item.price:
        raise InsufficientCoins(
            extra={"balance": locked.coins, "price": item.price},
        )

    locked.coins -= item.price
    if row is None:
        row = InventoryItem(user_id=user.id, item_key=key, quantity=0)
        session.add(row)
    row.quantity += 1

    session.add(Purchase(user_id=user.id, item_key=key, price_paid=item.price))
    await session.flush()

    return {
        "balance": locked.coins,
        "item": {"key": key, "owned": row.quantity},
    }


async def consume(session: AsyncSession, user: User, key: str, amount: int = 1) -> bool:
    """Spend a held consumable. False when there is nothing to spend."""
    row = await _inventory_row(session, user.id, key)
    if row is None or row.quantity < amount:
        return False
    row.quantity -= amount
    await session.flush()
    return True


async def badges(session: AsyncSession, user: User) -> list[dict]:
    """Every badge, earned or not, with progress on the unearned ones."""
    from app.modules.progress.service import BADGES

    earned = {
        row.badge_key: row.earned_at
        for row in (
            await session.execute(select(UserBadge).where(UserBadge.user_id == user.id))
        ).scalars()
    }

    # Where progress is measurable, show it; where a badge is a single
    # qualifying moment, "3 to go" would be meaningless.
    progress_for = {
        "first-step": (min(user.goals_completed, 1), 1),
        "week-one": (min(user.streak, 7), 7),
    }

    out = []
    for key, label in BADGES.items():
        earned_at = earned.get(key)
        progress = None
        if earned_at is None and key in progress_for:
            current, target = progress_for[key]
            progress = {"current": current, "target": target}
        out.append({"key": key, "label": label, "earned_at": earned_at, "progress": progress})
    return out

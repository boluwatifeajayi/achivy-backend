from typing import Annotated

from fastapi import APIRouter, Header
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.core import idempotency
from app.core.deps import CurrentUser, DbSession
from app.modules.shop import service
from app.modules.shop.schemas import (
    BadgeOut,
    BadgesOut,
    PurchasedItemOut,
    PurchaseIn,
    PurchaseOut,
    ShopItemOut,
    ShopOut,
)

router = APIRouter(tags=["shop"])


@router.get("/shop", response_model=ShopOut)
async def get_shop(user: CurrentUser, session: DbSession) -> ShopOut:
    data = await service.catalogue(session, user)
    return ShopOut(balance=data["balance"], items=[ShopItemOut(**i) for i in data["items"]])


@router.post("/shop/purchase", response_model=PurchaseOut)
async def buy(
    payload: PurchaseIn,
    user: CurrentUser,
    session: DbSession,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    """Debits atomically. Two taps must not overdraw."""
    guard = idempotency.Idempotent(session, user.id, idempotency_key, "shop.purchase")
    stored = await guard.existing_response()
    if stored is not None:
        body, code = stored
        return JSONResponse(body, status_code=code)

    await guard.claim()
    try:
        result = await service.purchase(session, user, payload.key)
        body = jsonable_encoder(
            PurchaseOut(balance=result["balance"], item=PurchasedItemOut(**result["item"])),
            by_alias=True,
        )
    except Exception:
        await guard.abandon()
        raise

    await guard.finish(200, body)
    return JSONResponse(body)


@router.get("/badges", response_model=BadgesOut)
async def get_badges(user: CurrentUser, session: DbSession) -> BadgesOut:
    return BadgesOut(badges=[BadgeOut(**b) for b in await service.badges(session, user)])

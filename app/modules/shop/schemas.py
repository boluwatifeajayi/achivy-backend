import datetime as dt

from app.core.schemas import Schema


class ShopItemOut(Schema):
    key: str
    name: str
    description: str | None = None
    price: int
    # A count for consumables, 0/1 for permanent items.
    owned: int
    consumable: bool


class ShopOut(Schema):
    balance: int
    items: list[ShopItemOut]


class PurchaseIn(Schema):
    key: str


class PurchasedItemOut(Schema):
    key: str
    owned: int


class PurchaseOut(Schema):
    balance: int
    item: PurchasedItemOut


class BadgeProgressOut(Schema):
    current: int
    target: int


class BadgeOut(Schema):
    key: str
    label: str
    earned_at: dt.datetime | None = None
    progress: BadgeProgressOut | None = None


class BadgesOut(Schema):
    badges: list[BadgeOut]

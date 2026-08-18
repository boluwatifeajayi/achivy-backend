"""Editorial seed data.

Groups are editorial rows with stable slugs the client deep-links to, so they
are seeded rather than user-created. Idempotent: safe to run on every deploy.
"""

import asyncio
import logging
from datetime import date

from sqlalchemy import select

from app.core.database import SessionFactory
from app.modules.groups.models import Group, GroupGoal
from app.modules.legal.models import LegalDocument
from app.modules.shop.models import ShopItem

log = logging.getLogger(__name__)

GROUPS = [
    {
        "id": "morning-club",
        "name": "Morning Club",
        "description": "Up before 7am, proof or it didn't happen.",
        "icon_key": "glass",
        "goal": {
            "label": "tasks before 9am",
            "target": 25,
            "metric": "completions_before_hour",
            "metric_param": 9,
        },
    },
    {
        "id": "half-marathon",
        "name": "Half Marathon Crew",
        "description": "Training together, running alone.",
        "icon_key": "run",
        "goal": {"label": "training runs", "target": 40, "metric": "completions"},
    },
    {
        "id": "deep-work",
        "name": "Deep Work",
        "description": "Two hours, no phone, no excuses.",
        "icon_key": "book",
        "goal": {"label": "focus blocks", "target": 30, "metric": "completions"},
    },
]


async def seed_groups() -> int:
    created = 0
    async with SessionFactory() as session:
        for spec in GROUPS:
            existing = await session.get(Group, spec["id"])
            if existing is not None:
                continue

            session.add(
                Group(
                    id=spec["id"],
                    name=spec["name"],
                    description=spec["description"],
                    icon_key=spec["icon_key"],
                )
            )
            goal = spec["goal"]
            session.add(
                GroupGoal(
                    group_id=spec["id"],
                    label=goal["label"],
                    target=goal["target"],
                    metric=goal["metric"],
                    metric_param=goal.get("metric_param"),
                )
            )
            created += 1

        await session.commit()
        total = len((await session.execute(select(Group.id))).scalars().all())

    log.info("seeded %d groups (%d total)", created, total)
    return created


SHOP_ITEMS = [
    {
        "key": "streak-freeze",
        "name": "Streak freeze",
        "description": "Protects your streak through one missed day.",
        "price": 150,
        "consumable": True,
        "position": 0,
    },
    {
        "key": "xp-boost",
        "name": "XP boost",
        "description": "Double XP on your next completion.",
        "price": 200,
        "consumable": True,
        "position": 1,
    },
    {
        "key": "gold-frame",
        "name": "Gold frame",
        "description": "A gold ring around your avatar, forever.",
        "price": 300,
        "consumable": False,
        "position": 2,
    },
    {
        "key": "confetti",
        "name": "Confetti",
        "description": "Celebrate a completion in style.",
        "price": 100,
        "consumable": True,
        "position": 3,
    },
]

LEGAL_DOCUMENTS = [
    {
        "slug": "terms",
        "title": "Terms of Service",
        "updated_on": date(2026, 8, 1),
        "sections": [
            {
                "heading": "1. Using Achivy",
                "body": (
                    "Achivy helps you finish what you start. You need an account to use it, "
                    "and you are responsible for what happens under yours."
                ),
            },
            {
                "heading": "2. Your content",
                "body": (
                    "Photos and captions you post stay yours. You give us permission to show "
                    "them to the people you share them with, and nothing further."
                ),
            },
            {
                "heading": "3. Ending your account",
                "body": (
                    "You can delete your account at any time from Settings. We keep it "
                    "recoverable for thirty days, then remove it permanently."
                ),
            },
        ],
    },
    {
        "slug": "privacy",
        "title": "Privacy Policy",
        "updated_on": date(2026, 8, 1),
        "sections": [
            {
                "heading": "What we collect",
                "body": (
                    "Your email, the tasks and goals you create, and the photos you choose to "
                    "upload as proof."
                ),
            },
            {
                "heading": "Photos",
                "body": (
                    "We strip location data from every photo before storing it, so a picture "
                    "taken at home does not publish your address."
                ),
            },
            {
                "heading": "Contacts",
                "body": (
                    "Contact matching sends only irreversible hashes. We never store the "
                    "hashes that do not match anyone."
                ),
            },
        ],
    },
    {
        "slug": "guidelines",
        "title": "Community Guidelines",
        "updated_on": date(2026, 8, 1),
        "sections": [
            {
                "heading": "Be encouraging",
                "body": (
                    "Nudges are for support. Aimed at someone repeatedly, "
                    "they are harassment."
                ),
            },
            {
                "heading": "Proof means proof",
                "body": (
                    "Post your own photos of your own work. Recycling "
                    "someone else's is cheating."
                ),
            },
            {
                "heading": "Reporting",
                "body": "Report anything that breaks these rules and we will look at it.",
            },
        ],
    },
]


async def seed_shop() -> int:
    created = 0
    async with SessionFactory() as session:
        for spec in SHOP_ITEMS:
            if await session.get(ShopItem, spec["key"]) is None:
                session.add(ShopItem(**spec))
                created += 1
        await session.commit()
    log.info("seeded %d shop items", created)
    return created


async def seed_legal() -> int:
    created = 0
    async with SessionFactory() as session:
        for spec in LEGAL_DOCUMENTS:
            if await session.get(LegalDocument, spec["slug"]) is None:
                session.add(LegalDocument(**spec))
                created += 1
        await session.commit()
    log.info("seeded %d legal documents", created)
    return created


async def seed_all() -> dict:
    return {
        "groups": await seed_groups(),
        "shop_items": await seed_shop(),
        "legal_documents": await seed_legal(),
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(asyncio.run(seed_all()))

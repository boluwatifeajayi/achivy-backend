"""Editorial seed data.

Groups are editorial rows with stable slugs the client deep-links to, so they
are seeded rather than user-created. Idempotent: safe to run on every deploy.
"""

import asyncio
import logging

from sqlalchemy import select

from app.core.database import SessionFactory
from app.modules.groups.models import Group, GroupGoal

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


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(f"created {asyncio.run(seed_groups())} groups")

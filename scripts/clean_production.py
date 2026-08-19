"""Remove test data from production, keeping the real account and seed data.

    docker compose run --rm api python scripts/clean_production.py          # dry run
    docker compose run --rm api python scripts/clean_production.py --apply

Keeps: the accounts in KEEP_HANDLES, the three editorial groups, the shop
catalogue and the legal documents. Removes the throwaway accounts the smoke
test created and everything they own, the groups and climbs it made, and the
leftover tasks and posts on the real account.

Database only. It prints the storage paths it orphans so they can be removed
with gcloud, which already has credentials — the container does not, and
mounting them in to delete a few blobs is not worth it.
"""

import asyncio
import sys

from sqlalchemy import delete, or_, select, update

from app.core.database import SessionFactory
from app.core.idempotency import IdempotencyKey
from app.modules.climbs.models import Climb, ClimbSession
from app.modules.feed.models import Comment, Post, PostLike, PostReaction, PostReport
from app.modules.groups.models import Group, GroupMember
from app.modules.media.models import MediaObject
from app.modules.messages.models import Conversation, ConversationParticipant, Message
from app.modules.notifications.models import Notification, NotificationActor
from app.modules.progress.models import LeagueEntry, LeagueSeason, StreakDay, WeeklyRecap
from app.modules.shop.models import InventoryItem, Purchase, UserBadge
from app.modules.social.models import Block, Follow, FollowRequest, Nudge
from app.modules.tasks.models import Task, TaskCompletion
from app.modules.users.models import HandleChange, User

APPLY = "--apply" in sys.argv

KEEP_HANDLES = ["bolu"]
EDITORIAL_GROUPS = ["morning-club", "half-marathon", "deep-work"]

JUNK_TASKS = ["Ship the API", "needs proof", "<script>alert(1)</script>"]
JUNK_TASK_LIKE = ["Swim 🏊%", "window %"]
JUNK_CLIMBS = ["100 group runs", "Private goal"]
JUNK_CLIMB_LIKE = ["W17%"]

# Everything that only existed to be tested against. Order does not matter:
# these are wiped wholesale rather than filtered.
WIPE = [
    NotificationActor,
    Notification,
    PostReaction,
    PostLike,
    PostReport,
    Comment,
    Post,
    Message,
    ConversationParticipant,
    Conversation,
    ClimbSession,
    TaskCompletion,
    StreakDay,
    LeagueEntry,
    LeagueSeason,
    WeeklyRecap,
    UserBadge,
    InventoryItem,
    Purchase,
    Nudge,
    Block,
    FollowRequest,
    Follow,
    HandleChange,
    IdempotencyKey,
    MediaObject,
]


async def main() -> None:
    async with SessionFactory() as session:
        users = (
            (await session.execute(select(User).where(User.handle.not_in(KEEP_HANDLES))))
            .scalars()
            .all()
        )
        groups = (
            (await session.execute(select(Group).where(Group.id.not_in(EDITORIAL_GROUPS))))
            .scalars()
            .all()
        )
        tasks = (
            (
                await session.execute(
                    select(Task).where(
                        or_(
                            Task.title.in_(JUNK_TASKS),
                            *[Task.title.like(p) for p in JUNK_TASK_LIKE],
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        climbs = (
            (
                await session.execute(
                    select(Climb).where(
                        or_(
                            Climb.title.in_(JUNK_CLIMBS),
                            *[Climb.title.like(p) for p in JUNK_CLIMB_LIKE],
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        media = (await session.execute(select(MediaObject))).scalars().all()
        kept = (
            (await session.execute(select(User).where(User.handle.in_(KEEP_HANDLES))))
            .scalars()
            .all()
        )

        print("DRY RUN — nothing will be deleted\n" if not APPLY else "APPLYING\n")
        print(f"accounts to remove ({len(users)}):")
        for user in users:
            print(f"  {user.handle:22} {user.email}")
        print(f"\ngroups to remove ({len(groups)}):")
        for group in groups:
            print(f"  {group.name}")
        print(f"\ntasks to remove ({len(tasks)}):")
        for title in sorted({t.title for t in tasks}):
            count = sum(1 for t in tasks if t.title == title)
            print(f"  {count} x {title!r}")
        print(f"\nclimbs to remove ({len(climbs)}):")
        for title in sorted({c.title for c in climbs}):
            count = sum(1 for c in climbs if c.title == title)
            print(f"  {count} x {title!r}")
        print(f"\nstorage objects orphaned ({len(media)})")

        print("\nkeeping, and resetting its test-generated progress:")
        for user in kept:
            print(
                f"  {user.handle}: xp={user.xp} coins={user.coins} streak={user.streak} "
                f"done={user.goals_completed} avatar={'yes' if user.avatar_url else 'no'}"
            )

        if not APPLY:
            print("\nre-run with --apply to delete")
            return

        print("\nremove these blobs with gcloud:")
        for item in media:
            print(f"  gcloud storage rm gs://achivy-media-prod/{item.path}")

        for model in WIPE:
            await session.execute(delete(model))

        group_ids = [g.id for g in groups]
        if group_ids:
            # Climbs and conversations reference a group by id without a
            # foreign key, so they will not cascade.
            await session.execute(delete(Climb).where(Climb.group_id.in_(group_ids)))
            await session.execute(delete(GroupMember).where(GroupMember.group_id.in_(group_ids)))
            await session.execute(delete(Group).where(Group.id.in_(group_ids)))
        if tasks:
            await session.execute(delete(Task).where(Task.id.in_([t.id for t in tasks])))
        if climbs:
            await session.execute(delete(Climb).where(Climb.id.in_([c.id for c in climbs])))
        if users:
            await session.execute(delete(User).where(User.id.in_([u.id for u in users])))

        # The kept account's progress came entirely from those tests. Leaving it
        # would be inventing a history that never happened.
        await session.execute(
            update(User)
            .where(User.handle.in_(KEEP_HANDLES))
            .values(
                xp=0,
                coins=0,
                streak=0,
                best_streak=0,
                goals_completed=0,
                level=1,
                avatar_url=None,
                avatar_blurhash=None,
            )
        )
        await session.commit()

        print("\nremaining:")
        for model, label in [
            (User, "users"),
            (Group, "groups"),
            (Task, "tasks"),
            (Climb, "climbs"),
            (Post, "posts"),
            (MediaObject, "media_objects"),
        ]:
            count = len((await session.execute(select(model))).scalars().all())
            print(f"  {label:16} {count}")


asyncio.run(main())

"""Every model in one import.

SQLAlchemy only registers a table on Base.metadata when its module is imported,
so anything that reflects over the schema — Alembic autogenerate, the test
harness's create_all — must import all of them first. Doing that here means a
new module is added in exactly one place and neither of those can silently
miss it.
"""

from app.core.database import Base
from app.core.idempotency import IdempotencyKey
from app.modules.auth.models import OAuthIdentity, PasswordResetToken, RefreshToken
from app.modules.climbs.models import (
    Climb,
    ClimbMilestone,
    ClimbPartner,
    ClimbSession,
    ClimbWatcher,
)
from app.modules.feed.models import Comment, Post, PostLike, PostReaction, PostReport
from app.modules.groups.models import Group, GroupGoal, GroupMember
from app.modules.legal.models import LegalDocument
from app.modules.media.models import MediaObject
from app.modules.messages.models import Conversation, ConversationParticipant, Message
from app.modules.notifications.models import Notification, NotificationActor
from app.modules.progress.models import (
    LeagueEntry,
    LeagueSeason,
    StreakDay,
    StreakFreeze,
    WeeklyRecap,
)
from app.modules.shop.models import InventoryItem, Purchase, ShopItem, UserBadge
from app.modules.social.models import Block, Follow, FollowRequest, Nudge
from app.modules.tasks.models import Task, TaskCompletion
from app.modules.users.models import HandleChange, PushToken, User, UserSettings

__all__ = [
    "Base",
    "Block",
    "Climb",
    "ClimbMilestone",
    "ClimbPartner",
    "ClimbSession",
    "ClimbWatcher",
    "Follow",
    "FollowRequest",
    "Group",
    "GroupGoal",
    "GroupMember",
    "HandleChange",
    "Notification",
    "NotificationActor",
    "Nudge",
    "IdempotencyKey",
    "Conversation",
    "ConversationParticipant",
    "LegalDocument",
    "MediaObject",
    "Message",
    "OAuthIdentity",
    "PasswordResetToken",
    "Comment",
    "Post",
    "PostLike",
    "PostReaction",
    "PostReport",
    "PushToken",
    "LeagueEntry",
    "LeagueSeason",
    "StreakDay",
    "StreakFreeze",
    "WeeklyRecap",
    "InventoryItem",
    "Purchase",
    "ShopItem",
    "UserBadge",
    "RefreshToken",
    "Task",
    "TaskCompletion",
    "User",
    "UserSettings",
]

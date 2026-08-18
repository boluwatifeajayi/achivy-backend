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
from app.modules.media.models import MediaObject
from app.modules.tasks.models import Task, TaskCompletion
from app.modules.users.models import HandleChange, PushToken, User, UserSettings

__all__ = [
    "Base",
    "HandleChange",
    "IdempotencyKey",
    "MediaObject",
    "OAuthIdentity",
    "PasswordResetToken",
    "PushToken",
    "RefreshToken",
    "Task",
    "TaskCompletion",
    "User",
    "UserSettings",
]

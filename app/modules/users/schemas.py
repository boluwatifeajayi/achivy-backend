"""User shapes on the wire.

One shape serves the authenticated user and everybody else, exactly as the
contract specifies. What differs is *entitlement*: fields the viewer may not
see are omitted rather than zeroed, because a zero is a claim and an absence
is not.
"""

from pydantic import model_serializer

from app.core.schemas import Schema
from app.modules.users.models import User

# Perspective- and entitlement-dependent. Omitted when None rather than sent
# as null, so the client can tell "not allowed to know" from "known to be zero".
_GATED = (
    "following",
    "followsYou",
    "follows_you",
    "mutualFollowers",
    "mutual_followers",
    "mutualFollowerCount",
    "mutual_follower_count",
    "level",
    "xp",
    "streak",
    "goalsCompleted",
    "goals_completed",
)


class UserOut(Schema):
    id: str
    name: str
    handle: str
    bio: str | None = None
    avatar_url: str | None = None
    avatar_blurhash: str | None = None
    avatar_tint: str | None = None
    is_private: bool = False

    # entitlement-gated
    level: int | None = None
    xp: int | None = None
    streak: int | None = None
    goals_completed: int | None = None

    # perspective-gated (absent on self)
    following: bool | None = None
    follows_you: bool | None = None
    mutual_followers: list["UserOut"] | None = None
    mutual_follower_count: int | None = None

    @model_serializer(mode="wrap")
    def _drop_unentitled(self, handler):
        data = handler(self)
        for key in _GATED:
            if key in data and data[key] is None:
                data.pop(key)
        return data

    @classmethod
    def from_user(
        cls,
        user: User,
        *,
        viewer: User | None = None,
        following: bool | None = None,
        follows_you: bool | None = None,
    ) -> "UserOut":
        is_self = viewer is not None and viewer.id == user.id

        # Private accounts keep their numbers to themselves. Following-based
        # entitlement arrives with the social graph in phase 6.
        show_stats = is_self or not user.is_private

        return cls(
            id=user.id,
            name=user.name,
            handle=user.handle,
            bio=user.bio,
            avatar_url=user.avatar_url,
            avatar_blurhash=user.avatar_blurhash,
            avatar_tint=user.avatar_tint,
            is_private=user.is_private,
            level=user.level if show_stats else None,
            xp=user.xp if show_stats else None,
            streak=user.streak if show_stats else None,
            goals_completed=user.goals_completed if show_stats else None,
            # "following" is meaningless about yourself, so it is absent, not false.
            following=None if is_self else following,
            follows_you=None if is_self else follows_you,
        )


class AccountDeletedOut(Schema):
    purge_at: str

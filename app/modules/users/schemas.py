"""User shapes on the wire.

One shape serves the authenticated user and everybody else, exactly as the
contract specifies. What differs is *entitlement*: fields the viewer may not
see are omitted rather than zeroed, because a zero is a claim and an absence
is not.
"""

import re
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_serializer

from app.core.schemas import Schema
from app.modules.users.models import User


def normalise_handle(value: str) -> str:
    """Shared with signup validation; defined here to keep users self-contained."""
    from app.modules.auth.schemas import normalise_handle as _normalise

    return _normalise(value)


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


# --------------------------------------------------------------------------
# GET /me
# --------------------------------------------------------------------------


class MeStats(Schema):
    goals_completed: int
    streak: int
    level: int
    xp: int
    coins: int


class ClimbsInProgress(Schema):
    count: int
    titles: list[str]


class MeOut(Schema):
    user: UserOut
    stats: MeStats
    climbs_in_progress: ClimbsInProgress
    group_count: int
    follower_count: int
    following_count: int


# --------------------------------------------------------------------------
# PATCH /me
# --------------------------------------------------------------------------

HEX_COLOUR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


class UpdateMeIn(Schema):
    """Every field optional; only what was sent is applied.

    Sending null and omitting a field mean different things — null clears the
    value, omission leaves it alone — so the service reads model_fields_set
    rather than checking for None.
    """

    name: str | None = Field(default=None, min_length=1, max_length=80)
    handle: str | None = None
    bio: str | None = Field(default=None, max_length=160)
    avatar_url: str | None = None
    avatar_tint: str | None = None
    phone_number: str | None = Field(default=None, max_length=32)
    # Not in the contract's PATCH /me, but the contract does say the zone is
    # changeable in Settings, and phase 4's streaks need it. Contract gap #7.
    timezone: str | None = None

    @field_validator("handle")
    @classmethod
    def _handle(cls, v: str | None) -> str | None:
        return normalise_handle(v) if v is not None else None

    @field_validator("avatar_tint")
    @classmethod
    def _tint(cls, v: str | None) -> str | None:
        if v is not None and not HEX_COLOUR.match(v):
            raise ValueError("Use a hex colour like #3B82F6.")
        return v

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            ZoneInfo(v)
        except Exception as exc:
            raise ValueError("Use an IANA timezone name like Europe/London.") from exc
        return v


class AvatarOut(Schema):
    avatar_url: str
    avatar_blurhash: str


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------


class NotificationSettingsOut(Schema):
    push_enabled: bool
    nudges: bool
    comments_and_reactions: bool
    friend_activity: bool
    weekly_recap: bool


class PrivacySettingsOut(Schema):
    private_account: bool
    show_streak_on_profile: bool
    friends_can_nudge: bool
    share_proof_to_feed: bool
    discoverable_by_phone: bool


class SettingsOut(Schema):
    notifications: NotificationSettingsOut
    privacy: PrivacySettingsOut


class NotificationSettingsPatch(Schema):
    push_enabled: bool | None = None
    nudges: bool | None = None
    comments_and_reactions: bool | None = None
    friend_activity: bool | None = None
    weekly_recap: bool | None = None


class PrivacySettingsPatch(Schema):
    private_account: bool | None = None
    show_streak_on_profile: bool | None = None
    friends_can_nudge: bool | None = None
    share_proof_to_feed: bool | None = None
    discoverable_by_phone: bool | None = None


class SettingsPatchIn(Schema):
    notifications: NotificationSettingsPatch | None = None
    privacy: PrivacySettingsPatch | None = None


class PushTokenIn(Schema):
    token: str = Field(min_length=1, max_length=255)
    platform: Literal["ios", "android"]

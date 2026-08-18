from fastapi import APIRouter, File, UploadFile, status

from app.core.deps import CurrentUser, DbSession
from app.modules.users import service
from app.modules.users.schemas import (
    AvatarOut,
    MeOut,
    NotificationSettingsOut,
    PrivacySettingsOut,
    PushTokenIn,
    SettingsOut,
    SettingsPatchIn,
    UpdateMeIn,
    UserOut,
)

router = APIRouter(prefix="/me", tags=["profile"])


def _settings_out(row) -> SettingsOut:
    return SettingsOut(
        notifications=NotificationSettingsOut.model_validate(row),
        privacy=PrivacySettingsOut.model_validate(row),
    )


@router.get("", response_model=MeOut)
async def get_me(user: CurrentUser, session: DbSession) -> MeOut:
    summary = await service.profile_summary(session, user)
    return MeOut(user=UserOut.from_user(user, viewer=user), **summary)


@router.patch("", response_model=UserOut)
async def update_me(payload: UpdateMeIn, user: CurrentUser, session: DbSession) -> UserOut:
    """Partial update. Only fields actually present in the body are applied,
    so sending null clears a value and omitting it leaves it alone."""
    changes = payload.model_dump(exclude_unset=True)
    updated = await service.update_profile(session, user, changes)
    return UserOut.from_user(updated, viewer=updated)


@router.post("/avatar", response_model=AvatarOut)
async def upload_avatar(
    user: CurrentUser, session: DbSession, file: UploadFile = File(...)
) -> AvatarOut:
    """Uploads and returns a URL; it does not set the avatar. The client sends
    the returned URL back with the rest of the form on Save."""
    raw = await file.read()
    media = await service.store_avatar(session, user, raw, (file.content_type or "").lower())
    return AvatarOut(avatar_url=media.url, avatar_blurhash=media.blurhash or "")


@router.delete("/avatar", response_model=UserOut)
async def delete_avatar(user: CurrentUser, session: DbSession) -> UserOut:
    """Returns the updated user rather than 204, so every avatar on screen
    re-renders from one response."""
    updated = await service.clear_avatar(session, user)
    return UserOut.from_user(updated, viewer=updated)


@router.get("/settings", response_model=SettingsOut)
async def get_settings(user: CurrentUser, session: DbSession) -> SettingsOut:
    return _settings_out(await service.get_settings_row(session, user))


@router.patch("/settings", response_model=SettingsOut)
async def patch_settings(
    payload: SettingsPatchIn, user: CurrentUser, session: DbSession
) -> SettingsOut:
    """Returns the full settings object, not 204: the client writes
    optimistically on toggle and needs something to reconcile against."""
    patch = payload.model_dump(exclude_unset=True, exclude_none=True)
    return _settings_out(await service.update_settings(session, user, patch))


@router.post("/push-token", status_code=status.HTTP_204_NO_CONTENT)
async def register_push_token(payload: PushTokenIn, user: CurrentUser, session: DbSession) -> None:
    """Stores the token. Nothing sends to it yet."""
    await service.register_push_token(session, user, payload.token, payload.platform)

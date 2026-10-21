from fastapi import APIRouter, BackgroundTasks, Query, Request, Response, status

from app.core.deps import CurrentUser, DbSession, client_ip, get_user_by_handle, rate_limit
from app.core.errors import ValidationFailed
from app.modules.auth import service
from app.modules.auth.schemas import (
    ConfirmAccountDeletionIn,
    DeleteAccountIn,
    ForgotPasswordIn,
    HandleAvailableOut,
    LoginIn,
    OAuthIn,
    RefreshIn,
    RequestAccountDeletionIn,
    ResetPasswordIn,
    SessionOut,
    SignupIn,
    VerifyResetCodeIn,
    normalise_handle,
)
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/auth", tags=["auth"])
# /account sits outside /auth in the contract, so it gets its own router.
account_router = APIRouter(tags=["account"])


@router.post("/signup", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
async def signup(payload: SignupIn, session: DbSession, background: BackgroundTasks) -> SessionOut:
    """Signup is a three-step wizard client-side but a single request, so a
    partial account never exists."""
    user = await service.create_user(
        session,
        email=payload.email,
        name=payload.name,
        handle=payload.handle,
        password=payload.password,
    )
    access, refresh, expires_in = await service.issue_session(session, user)

    # Commit before handing over a credential the client will use immediately.
    # Two reasons this cannot be left to the request teardown: FastAPI closes
    # yield-dependencies after the response is sent, and it runs background
    # tasks first — so the welcome email's SMTP round trip was delaying this
    # commit by a second or more. In that window the token was valid and the
    # account did not exist yet, and GET /me answered 401.
    await session.commit()

    # After the response, so nobody waits on SMTP to finish signing up.
    background.add_task(service.send_welcome, user.email, user.name)
    return SessionOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=expires_in,
        user=UserOut.from_user(user, viewer=user),
    )


@router.get("/handle-available", response_model=HandleAvailableOut)
async def handle_available(
    request: Request,
    session: DbSession,
    handle: str = Query(min_length=1, max_length=30),
) -> HandleAvailableOut:
    # This endpoint enumerates users, so it is capped per IP.
    await rate_limit("handle-check", client_ip(request), limit=30, window_seconds=60)

    try:
        normalised = normalise_handle(handle)
    except ValueError as exc:
        raise ValidationFailed(str(exc), field="handle") from exc

    taken = await get_user_by_handle(session, normalised) is not None
    return HandleAvailableOut(
        available=not taken,
        suggestions=await service.handle_suggestions(session, normalised) if taken else [],
    )


@router.post("/login", response_model=SessionOut)
async def login(payload: LoginIn, request: Request, session: DbSession) -> SessionOut:
    await rate_limit("login", client_ip(request), limit=10, window_seconds=300)

    user = await service.authenticate(session, payload.email, payload.password)
    access, refresh, expires_in = await service.issue_session(session, user)
    # The refresh token has to be durable before the client holds it.
    await session.commit()
    return SessionOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=expires_in,
        user=UserOut.from_user(user, viewer=user),
    )


@router.post("/oauth/{provider}", response_model=SessionOut)
async def oauth(
    provider: str, payload: OAuthIn, session: DbSession, background: BackgroundTasks
) -> SessionOut:
    """Apple / Google native sign-in.

    Written but not yet exercised: verification needs the provider client IDs,
    which arrive with the mobile build. Until then this returns a clear error
    rather than pretending to work.
    """
    from app.modules.auth import oauth as oauth_service

    user, is_new = await oauth_service.sign_in(
        session, provider, payload.identity_token, client_name=payload.name
    )
    access, refresh, expires_in = await service.issue_session(session, user)
    await session.commit()
    if is_new:
        # Arriving through Google is still arriving for the first time.
        background.add_task(service.send_welcome, user.email, user.name)
    return SessionOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=expires_in,
        user=UserOut.from_user(user, viewer=user),
        is_new_user=is_new,
    )


@router.post("/refresh", response_model=SessionOut)
async def refresh_session(payload: RefreshIn, session: DbSession) -> SessionOut:
    user, access, refresh, expires_in = await service.rotate_refresh_token(
        session, payload.refresh_token
    )
    # Rotation retires the old token and issues a new one. If that is not
    # durable before the response, a client that retries immediately can find
    # both tokens unusable.
    await session.commit()
    return SessionOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=expires_in,
        user=UserOut.from_user(user, viewer=user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(payload: RefreshIn, session: DbSession, _: CurrentUser) -> Response:
    # Always 204, even if the token was already revoked.
    await service.revoke_refresh_token(session, payload.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/password/forgot", status_code=status.HTTP_204_NO_CONTENT)
async def forgot_password(
    payload: ForgotPasswordIn, request: Request, session: DbSession
) -> Response:
    await rate_limit("forgot", client_ip(request), limit=5, window_seconds=900)
    # 204 whether or not the address exists — the screen says "we'll email a
    # code" regardless, and doing otherwise leaks membership.
    await service.start_password_reset(session, payload.email)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/password/verify", status_code=status.HTTP_204_NO_CONTENT)
async def verify_reset_code(
    payload: VerifyResetCodeIn, request: Request, session: DbSession
) -> Response:
    await rate_limit("reset", client_ip(request), limit=20, window_seconds=900)
    await service.verify_password_reset_code(session, payload.email, payload.code)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    payload: ResetPasswordIn, request: Request, session: DbSession
) -> Response:
    await rate_limit("reset", client_ip(request), limit=20, window_seconds=900)
    await service.finish_password_reset(session, payload.email, payload.code, payload.password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@account_router.post("/account/delete/code", status_code=status.HTTP_204_NO_CONTENT)
async def request_account_deletion_code(user: CurrentUser, session: DbSession) -> Response:
    """Step one of deleting an account: emails a one-time code to confirm it."""
    await rate_limit("delete-code", user.id, limit=5, window_seconds=900)
    await service.start_account_deletion(session, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@account_router.post("/account/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    payload: DeleteAccountIn, user: CurrentUser, session: DbSession
) -> Response:
    """Permanently deletes the account, immediately. Needs the code from
    `/account/delete/code`."""
    await rate_limit("delete", user.id, limit=20, window_seconds=900)
    await service.delete_account(session, user, payload.code)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@account_router.post("/account/delete/request", status_code=status.HTTP_204_NO_CONTENT)
async def request_account_deletion_by_email(
    payload: RequestAccountDeletionIn, request: Request, session: DbSession
) -> Response:
    """Public — the Delete account page on the website, for people who no longer
    have the app. Emails a one-time code. `204` whether or not the address has
    an account, so it can't be used to find out who does."""
    await rate_limit("delete-request", client_ip(request), limit=5, window_seconds=900)
    await service.start_account_deletion_by_email(session, payload.email)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@account_router.post("/account/delete/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def confirm_account_deletion_by_email(
    payload: ConfirmAccountDeletionIn, request: Request, session: DbSession
) -> Response:
    """Public — spends the emailed code and permanently deletes the account."""
    await rate_limit("delete-confirm", client_ip(request), limit=20, window_seconds=900)
    await service.delete_account_by_email(session, payload.email, payload.code)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

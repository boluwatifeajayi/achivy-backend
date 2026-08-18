"""The single error envelope from the API contract.

    {"error": {"code": ..., "message": ..., "field": ...}}

`code` is a stable machine string the client branches on; `message` is fallback
copy and is never parsed by the client.
"""

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "internal"
    message: str = "Something went wrong."

    def __init__(
        self,
        message: str | None = None,
        *,
        field: str | None = None,
        extra: dict | None = None,
    ) -> None:
        self.message = message or self.message
        self.field = field
        self.extra = extra or {}
        super().__init__(self.message)

    def body(self) -> dict:
        error: dict = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error, **self.extra}


class ValidationFailed(AppError):
    status_code = 400
    code = "validation_failed"
    message = "Some of the values you sent are not valid."


class TokenExpired(AppError):
    status_code = 401
    code = "token_expired"
    message = "Your session has expired."


class TokenInvalid(AppError):
    status_code = 401
    code = "token_invalid"
    message = "Please sign in again."


class InvalidCredentials(AppError):
    # Same response for a wrong password and an unknown email — never reveal which.
    status_code = 401
    code = "invalid_credentials"
    message = "That email or password is not right."


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"
    message = "You do not have access to that."


class NotFound(AppError):
    status_code = 404
    code = "not_found"
    message = "Not found."


class HandleTaken(AppError):
    status_code = 409
    code = "handle_taken"
    message = "That handle is already in use."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message, field="handle")


class EmailTaken(AppError):
    status_code = 409
    code = "email_taken"
    message = "That email is already registered."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message, field="email")


class AlreadyCompleted(AppError):
    status_code = 409
    code = "already_completed"
    message = "That task is already completed."


class InsufficientCoins(AppError):
    status_code = 402
    code = "insufficient_coins"
    message = "You do not have enough coins."


class FileTooLarge(AppError):
    status_code = 413
    code = "file_too_large"
    message = "That file is too large."


class UnsupportedMediaType(AppError):
    status_code = 415
    code = "unsupported_media_type"
    message = "That file type is not supported."


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"
    message = "Too many requests. Try again shortly."

    def __init__(self, retry_after: int = 60) -> None:
        super().__init__()
        self.retry_after = retry_after


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = {}
        if isinstance(exc, RateLimited):
            headers["Retry-After"] = str(exc.retry_after)
        return JSONResponse(exc.body(), status_code=exc.status_code, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = [str(p) for p in first.get("loc", []) if p not in ("body", "query", "path")]
        err = ValidationFailed(
            first.get("msg", "That value is not valid."),
            field=".".join(loc) or None,
        )
        return JSONResponse(err.body(), status_code=err.status_code)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        mapping = {
            401: "token_invalid",
            403: "forbidden",
            404: "not_found",
            405: "method_not_allowed",
        }
        code = mapping.get(exc.status_code, "internal")
        return JSONResponse(
            {"error": {"code": code, "message": str(exc.detail)}},
            status_code=exc.status_code,
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        # Never leak internals to the client; the traceback goes to logs/Sentry.
        return JSONResponse(
            {"error": {"code": "internal", "message": "Something went wrong."}},
            status_code=500,
        )

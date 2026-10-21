import re

from pydantic import EmailStr, Field, field_validator, model_serializer

from app.core.config import settings
from app.core.schemas import Schema
from app.modules.users.schemas import UserOut

HANDLE_RE = re.compile(r"^[a-z0-9_]{3,20}$")


def normalise_handle(value: str) -> str:
    handle = value.strip().lstrip("@").lower()
    if not HANDLE_RE.match(handle):
        raise ValueError("Handles are 3-20 characters: letters, numbers and underscores.")
    return handle


class SignupIn(Schema):
    email: EmailStr
    name: str = Field(min_length=1, max_length=80)
    handle: str
    password: str
    agreed_to_terms: bool

    @field_validator("handle")
    @classmethod
    def _handle(cls, v: str) -> str:
        return normalise_handle(v)

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        if len(v) < settings.password_min_length:
            raise ValueError(f"Use at least {settings.password_min_length} characters.")
        return v

    @field_validator("agreed_to_terms")
    @classmethod
    def _terms(cls, v: bool) -> bool:
        if not v:
            raise ValueError("You need to accept the terms to continue.")
        return v


class LoginIn(Schema):
    email: EmailStr
    password: str


class RefreshIn(Schema):
    refresh_token: str


class ForgotPasswordIn(Schema):
    email: EmailStr


def _clean_code(value: str) -> str:
    code = value.strip().replace(" ", "")
    if not (code.isdigit() and len(code) == 6):
        raise ValueError("Enter the 6-digit code from your email.")
    return code


class RequestAccountDeletionIn(Schema):
    email: EmailStr


class ConfirmAccountDeletionIn(Schema):
    email: EmailStr
    code: str

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        return _clean_code(v)


class DeleteAccountIn(Schema):
    code: str

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        return _clean_code(v)


class VerifyResetCodeIn(Schema):
    email: EmailStr
    code: str

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        return _clean_code(v)


class ResetPasswordIn(Schema):
    email: EmailStr
    code: str
    password: str

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        return _clean_code(v)

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        if len(v) < settings.password_min_length:
            raise ValueError(f"Use at least {settings.password_min_length} characters.")
        return v


class OAuthIn(Schema):
    identity_token: str
    nonce: str | None = None
    # Apple hands this back in the native response only on the account's
    # first authorisation — never in the identity token itself, and never
    # again after. Google's identity token carries a name claim directly.
    name: str | None = None


class SessionOut(Schema):
    access_token: str
    refresh_token: str
    expires_in: int
    user: UserOut
    # OAuth only: the client routes a brand-new account into Find friends
    # instead of the feed. Absent everywhere else rather than null.
    is_new_user: bool | None = None

    @model_serializer(mode="wrap")
    def _drop_absent_is_new_user(self, handler):
        data = handler(self)
        for key in ("isNewUser", "is_new_user"):
            if key in data and data[key] is None:
                data.pop(key)
        return data


class HandleAvailableOut(Schema):
    available: bool
    suggestions: list[str] = []

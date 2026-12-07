"""Pydantic v2 schemas for authentication workflows."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.constants import SUPPORTED_CURRENCIES


def _validate_strong_password(password: str) -> str:
    """Enforce baseline password strength policy."""
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if len(password) > 128:
        raise ValueError("Password must be at most 128 characters long.")
    has_upper = any(ch.isupper() for ch in password)
    has_lower = any(ch.islower() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_upper and has_lower and has_digit):
        raise ValueError(
            "Password must include at least one uppercase letter, "
            "one lowercase letter, and one digit."
        )
    return password


class RegisterRequest(BaseModel):
    """New account registration request."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=150)
    preferred_currency: str = Field(default="INR", min_length=3, max_length=3)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    language: str = Field(default="en-IN", min_length=2, max_length=16)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        """Normalize email to lowercase trimmed form."""
        return str(v).strip().lower()

    @field_validator("full_name")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        """Trim and validate non-empty full name."""
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Full name cannot be blank.")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        """Validate password complexity requirements."""
        return _validate_strong_password(v)

    @field_validator("preferred_currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        """Normalize currency code and validate support."""
        code = v.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{code}'.")
        return code


class LoginRequest(BaseModel):
    """Email/password authentication request."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    device_name: str | None = Field(default=None, max_length=150)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        """Normalize email to lowercase trimmed form."""
        return str(v).strip().lower()


class RefreshTokenRequest(BaseModel):
    """Token refresh request."""

    refresh_token: str = Field(min_length=20)


class LogoutRequest(BaseModel):
    """Optional refresh token payload for session logout."""

    refresh_token: str | None = Field(default=None, min_length=20)


class VerifyEmailRequest(BaseModel):
    """Email verification token submission."""

    token: str = Field(min_length=16, max_length=256)


class ResendVerificationRequest(BaseModel):
    """Request to resend an email verification token."""

    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        """Normalize email to lowercase trimmed form."""
        return str(v).strip().lower()


class ForgotPasswordRequest(BaseModel):
    """Request to initiate password reset workflow."""

    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        """Normalize email to lowercase trimmed form."""
        return str(v).strip().lower()


class ResetPasswordRequest(BaseModel):
    """Password reset completion using single-use reset token."""

    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        """Validate new password complexity requirements."""
        return _validate_strong_password(v)


class ChangePasswordRequest(BaseModel):
    """Authenticated password update request."""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        """Validate new password complexity requirements."""
        return _validate_strong_password(v)


class TokenPairResponse(BaseModel):
    """JWT access + refresh token pair returned upon login/register/refresh."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    session_id: UUID


class AuthenticatedUserResponse(BaseModel):
    """Sanitized authenticated user summary for /auth/me and auth responses."""

    id: UUID
    email: EmailStr
    is_active: bool
    is_verified: bool
    mfa_enabled: bool
    role: str
    full_name: str
    preferred_currency: str
    created_at: datetime
    last_login_at: datetime | None = None


class AuthSessionResponse(BaseModel):
    """Combined user summary and token pair response."""

    user: AuthenticatedUserResponse
    tokens: TokenPairResponse


class MessageResponse(BaseModel):
    """Generic non-enumerating status message response."""

    message: str

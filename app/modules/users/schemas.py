"""Pydantic v2 schemas for user profile, preferences, and active sessions."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.constants import SUPPORTED_CURRENCIES

_AVAILABLE_TIMEZONES = available_timezones()


class UserProfileResponse(BaseModel):
    """Authenticated user's profile aligned with Flutter UserProfile model."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    email: EmailStr
    full_name: str
    profile_image_url: str | None = None
    phone_number: str | None = None
    primary_goal: str | None = None
    budgeting_style: str | None = None
    monthly_income: Decimal | None = None
    is_verified: bool
    created_at: datetime
    updated_at: datetime


class UserProfileUpdate(BaseModel):
    """Updatable profile fields."""

    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    profile_image_url: str | None = Field(default=None, max_length=2048)
    phone_number: str | None = Field(default=None, max_length=32)
    primary_goal: str | None = Field(default=None, max_length=200)
    budgeting_style: str | None = Field(default=None, max_length=100)
    monthly_income: Decimal | None = Field(default=None, ge=Decimal("0.00"))

    @field_validator("full_name")
    @classmethod
    def strip_full_name(cls, v: str | None) -> str | None:
        """Trim surrounding whitespace and forbid blank names."""
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Full name cannot be blank.")
        return cleaned


class UserPreferencesResponse(BaseModel):
    """User preferences payload."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    preferred_currency: str
    timezone: str
    language: str
    appearance: Literal["light", "dark", "system"]
    is_dark_mode: bool
    notifications_enabled: bool
    email_notifications_enabled: bool
    push_notifications_enabled: bool
    budget_alerts_enabled: bool
    security_alerts_enabled: bool
    biometric_enabled: bool
    hide_balance: bool
    updated_at: datetime


class UserPreferencesUpdate(BaseModel):
    """Partial update payload for user preferences."""

    preferred_currency: str | None = Field(default=None, min_length=3, max_length=3)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    language: str | None = Field(default=None, min_length=2, max_length=16)
    appearance: Literal["light", "dark", "system"] | None = None
    is_dark_mode: bool | None = None
    notifications_enabled: bool | None = None
    email_notifications_enabled: bool | None = None
    push_notifications_enabled: bool | None = None
    budget_alerts_enabled: bool | None = None
    security_alerts_enabled: bool | None = None
    biometric_enabled: bool | None = None
    hide_balance: bool | None = None

    @field_validator("preferred_currency")
    @classmethod
    def validate_currency(cls, v: str | None) -> str | None:
        """Normalize and validate ISO 4217 currency code."""
        if v is None:
            return None
        code = v.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(
                f"Unsupported currency '{code}'. Supported: {sorted(SUPPORTED_CURRENCIES)}"
            )
        return code

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str | None) -> str | None:
        """Ensure timezone is a valid IANA timezone identifier."""
        if v is None:
            return None
        tz = v.strip()
        if tz not in _AVAILABLE_TIMEZONES and tz != "UTC":
            raise ValueError(f"Invalid IANA timezone: '{tz}'.")
        return tz


class UserSessionResponse(BaseModel):
    """Active or historical user device session."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    device_name: str | None = None
    user_agent: str | None = None
    ip_address: str | None = None
    is_revoked: bool
    revoked_at: datetime | None = None
    last_active_at: datetime
    expires_at: datetime
    created_at: datetime
    is_current: bool = False

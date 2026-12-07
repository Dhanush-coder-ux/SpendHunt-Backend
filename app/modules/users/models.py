"""SQLAlchemy 2.x ORM models for Users, UserProfiles, and UserPreferences."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.modules.authentication.models import (
        EmailVerificationToken,
        PasswordResetToken,
        RefreshToken,
        UserSession,
    )


class User(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Core user identity record with Argon2id credentials and account status."""

    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_email_active", "email", "is_active"),
        CheckConstraint("email = lower(trim(email))", name="email_normalized"),
    )

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    role: Mapped[str] = mapped_column(String(32), default="user", server_default="user")
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    profile: Mapped["UserProfile"] = relationship(
        "UserProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    preferences: Mapped["UserPreferences"] = relationship(
        "UserPreferences",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    sessions: Mapped[list["UserSession"]] = relationship(
        "UserSession",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        "RefreshToken",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    password_reset_tokens: Mapped[list["PasswordResetToken"]] = relationship(
        "PasswordResetToken",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    email_verification_tokens: Mapped[list["EmailVerificationToken"]] = relationship(
        "EmailVerificationToken",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class UserProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User personal profile and financial onboarding metadata."""

    __tablename__ = "user_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    profile_image_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    primary_goal: Mapped[str | None] = mapped_column(String(200), nullable=True)
    budgeting_style: Mapped[str | None] = mapped_column(String(100), nullable=True)
    monthly_income: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="profile")


class UserPreferences(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User localization, appearance, security UX, and notification preferences."""

    __tablename__ = "user_preferences"
    __table_args__ = (
        CheckConstraint(
            "length(preferred_currency) = 3",
            name="preferred_currency_iso_length",
        ),
        CheckConstraint(
            "appearance IN ('light', 'dark', 'system')",
            name="appearance_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    preferred_currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    timezone: Mapped[str] = mapped_column(
        String(64), default="Asia/Kolkata", server_default="Asia/Kolkata", nullable=False
    )
    language: Mapped[str] = mapped_column(
        String(16), default="en-IN", server_default="en-IN", nullable=False
    )
    appearance: Mapped[str] = mapped_column(
        String(16), default="system", server_default="system", nullable=False
    )
    is_dark_mode: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    email_notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    push_notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    budget_alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    security_alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    biometric_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    hide_balance: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    user: Mapped["User"] = relationship("User", back_populates="preferences")

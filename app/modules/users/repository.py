"""Tenant-isolated repository for users, profiles, preferences, and user sessions."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.authentication.models import RefreshToken, UserSession
from app.modules.users.models import User, UserPreferences, UserProfile


class UserRepository:
    """Data access layer for User, UserProfile, UserPreferences, and UserSession."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: UUID, *, with_relations: bool = False) -> User | None:
        """Fetch user by ID, optionally preloading profile and preferences."""
        stmt = select(User).where(User.id == user_id)
        if with_relations:
            stmt = stmt.options(selectinload(User.profile), selectinload(User.preferences))
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str, *, with_relations: bool = False) -> User | None:
        """Fetch user by normalized lowercase email."""
        normalized = email.strip().lower()
        stmt = select(User).where(User.email == normalized)
        if with_relations:
            stmt = stmt.options(selectinload(User.profile), selectinload(User.preferences))
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_user_with_defaults(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str,
        preferred_currency: str = "INR",
        timezone: str = "Asia/Kolkata",
        language: str = "en-IN",
    ) -> User:
        """Create User, UserProfile, and UserPreferences atomically."""
        user = User(
            email=email.strip().lower(),
            password_hash=password_hash,
            is_active=True,
            is_verified=False,
        )
        profile = UserProfile(
            user=user,
            full_name=full_name.strip(),
        )
        preferences = UserPreferences(
            user=user,
            preferred_currency=preferred_currency.strip().upper(),
            timezone=timezone.strip(),
            language=language.strip(),
        )
        self._session.add_all([user, profile, preferences])
        await self._session.flush()
        return user

    async def get_profile_by_user_id(self, user_id: UUID) -> UserProfile | None:
        """Fetch UserProfile strictly scoped to user_id."""
        stmt = select(UserProfile).where(UserProfile.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def update_profile(self, profile: UserProfile, updates: dict[str, Any]) -> UserProfile:
        """Apply validated updates to a UserProfile."""
        for field, value in updates.items():
            setattr(profile, field, value)
        await self._session.flush()
        return profile

    async def get_preferences_by_user_id(self, user_id: UUID) -> UserPreferences | None:
        """Fetch UserPreferences strictly scoped to user_id."""
        stmt = select(UserPreferences).where(UserPreferences.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def update_preferences(
        self, preferences: UserPreferences, updates: dict[str, Any]
    ) -> UserPreferences:
        """Apply validated updates to UserPreferences."""
        for field, value in updates.items():
            setattr(preferences, field, value)
        await self._session.flush()
        return preferences

    async def list_sessions_for_user(self, user_id: UUID) -> list[UserSession]:
        """List all sessions belonging strictly to user_id."""
        stmt = (
            select(UserSession)
            .where(UserSession.user_id == user_id)
            .order_by(UserSession.last_active_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_session_for_user(self, *, session_id: UUID, user_id: UUID) -> UserSession | None:
        """Fetch a single session only if owned by user_id (IDOR safe)."""
        stmt = select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def revoke_session_for_user(
        self,
        *,
        session_id: UUID,
        user_id: UUID,
        revoked_at: datetime,
        reason: str = "user_revoked_session",
    ) -> bool:
        """Revoke target session and its refresh tokens if owned by user_id."""
        session_stmt = (
            update(UserSession)
            .where(
                UserSession.id == session_id,
                UserSession.user_id == user_id,
                UserSession.is_revoked.is_(False),
            )
            .values(is_revoked=True, revoked_at=revoked_at)
        )
        res = await self._session.execute(session_stmt)
        rowcount = getattr(res, "rowcount", 0) or 0
        if rowcount == 0:
            return False

        token_stmt = (
            update(RefreshToken)
            .where(
                RefreshToken.session_id == session_id,
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at, revoked_reason=reason)
        )
        await self._session.execute(token_stmt)
        await self._session.flush()
        return True

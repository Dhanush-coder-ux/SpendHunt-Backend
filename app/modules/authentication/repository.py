"""Repository for sessions, refresh token rotation, verification, and password reset tokens."""

import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.authentication.models import (
    EmailVerificationToken,
    PasswordResetToken,
    RefreshToken,
    UserSession,
)


class AuthRepository:
    """Data access layer for authentication sessions and cryptographic token records."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_session(
        self,
        *,
        user_id: UUID,
        device_name: str | None,
        user_agent: str | None,
        ip_address: str | None,
        now: datetime,
        expires_at: datetime,
    ) -> UserSession:
        """Create and flush a new authenticated UserSession."""
        user_session = UserSession(
            user_id=user_id,
            device_name=device_name,
            user_agent=user_agent[:512] if user_agent else None,
            ip_address=ip_address[:64] if ip_address else None,
            is_revoked=False,
            last_active_at=now,
            expires_at=expires_at,
        )
        self._session.add(user_session)
        await self._session.flush()
        return user_session

    async def get_active_session_for_user(
        self, *, session_id: UUID, user_id: UUID, now: datetime
    ) -> UserSession | None:
        """Fetch an unrevoked, unexpired session owned by user_id."""
        stmt = select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == user_id,
            UserSession.is_revoked.is_(False),
            UserSession.expires_at > now,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def touch_session(self, *, session_id: UUID, user_id: UUID, now: datetime) -> None:
        """Update session last_active_at timestamp."""
        stmt = (
            update(UserSession)
            .where(UserSession.id == session_id, UserSession.user_id == user_id)
            .values(last_active_at=now)
        )
        await self._session.execute(stmt)

    async def revoke_session(
        self,
        *,
        session_id: UUID,
        user_id: UUID,
        revoked_at: datetime,
        reason: str,
    ) -> None:
        """Revoke one user-owned session and all its refresh tokens."""
        await self._session.execute(
            update(UserSession)
            .where(UserSession.id == session_id, UserSession.user_id == user_id)
            .values(is_revoked=True, revoked_at=revoked_at)
        )
        await self._session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.session_id == session_id,
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at, revoked_reason=reason)
        )
        await self._session.flush()

    async def revoke_all_user_sessions(
        self,
        *,
        user_id: UUID,
        revoked_at: datetime,
        reason: str,
    ) -> None:
        """Revoke every active session and refresh token belonging to user_id."""
        await self._session.execute(
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.is_revoked.is_(False))
            .values(is_revoked=True, revoked_at=revoked_at)
        )
        await self._session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=revoked_at, revoked_reason=reason)
        )
        await self._session.flush()

    async def create_refresh_token(
        self,
        *,
        token_id: UUID | None = None,
        user_id: UUID,
        session_id: UUID,
        token_hash: str,
        token_family: UUID,
        expires_at: datetime,
        parent_token_id: UUID | None = None,
    ) -> RefreshToken:
        """Persist a hashed refresh token record."""
        record = RefreshToken(
            id=token_id or uuid.uuid4(),
            user_id=user_id,
            session_id=session_id,
            token_hash=token_hash,
            token_family=token_family,
            parent_token_id=parent_token_id,
            expires_at=expires_at,
        )
        self._session.add(record)
        await self._session.flush()
        return record

    async def get_refresh_token_by_hash_for_update(
        self, *, token_hash: str, user_id: UUID
    ) -> RefreshToken | None:
        """Fetch refresh token scoped to user_id with row-level lock when supported."""
        stmt = (
            select(RefreshToken)
            .where(RefreshToken.token_hash == token_hash, RefreshToken.user_id == user_id)
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def mark_refresh_token_used_atomically(
        self,
        *,
        token_id: UUID,
        user_id: UUID,
        used_at: datetime,
        replaced_by_token_id: UUID,
    ) -> bool:
        """Atomically consume an unused, unrevoked refresh token. Returns False on race."""
        stmt = (
            update(RefreshToken)
            .where(
                RefreshToken.id == token_id,
                RefreshToken.user_id == user_id,
                RefreshToken.used_at.is_(None),
                RefreshToken.revoked_at.is_(None),
            )
            .values(used_at=used_at, replaced_by_token_id=replaced_by_token_id)
        )
        result = await self._session.execute(stmt)
        return (getattr(result, "rowcount", 0) or 0) == 1

    async def revoke_token_family(
        self,
        *,
        user_id: UUID,
        token_family: UUID,
        revoked_at: datetime,
        reason: str,
    ) -> None:
        """Revoke an entire refresh token family and its linked sessions upon reuse detection."""
        session_ids_stmt = select(RefreshToken.session_id).where(
            RefreshToken.user_id == user_id,
            RefreshToken.token_family == token_family,
        )
        await self._session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id == user_id,
                RefreshToken.token_family == token_family,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at, revoked_reason=reason)
        )
        await self._session.execute(
            update(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.id.in_(session_ids_stmt),
                UserSession.is_revoked.is_(False),
            )
            .values(is_revoked=True, revoked_at=revoked_at)
        )
        await self._session.flush()

    async def create_email_verification_token(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
        now: datetime,
    ) -> EmailVerificationToken:
        """Invalidate prior unused verification tokens and issue a new hashed token."""
        await self._session.execute(
            update(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        record = EmailVerificationToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        self._session.add(record)
        await self._session.flush()
        return record

    async def consume_email_verification_token(
        self, *, token_hash: str, now: datetime
    ) -> EmailVerificationToken | None:
        """Fetch and atomically consume a valid unused email verification token."""
        stmt = select(EmailVerificationToken).where(
            EmailVerificationToken.token_hash == token_hash,
            EmailVerificationToken.used_at.is_(None),
            EmailVerificationToken.expires_at > now,
        )
        result = await self._session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        update_res = await self._session.execute(
            update(EmailVerificationToken)
            .where(
                EmailVerificationToken.id == record.id,
                EmailVerificationToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        if (getattr(update_res, "rowcount", 0) or 0) != 1:
            return None
        return record

    async def create_password_reset_token(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
        now: datetime,
    ) -> PasswordResetToken:
        """Invalidate prior unused reset tokens and issue a new hashed reset token."""
        await self._session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user_id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        record = PasswordResetToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        self._session.add(record)
        await self._session.flush()
        return record

    async def consume_password_reset_token(
        self, *, token_hash: str, now: datetime
    ) -> PasswordResetToken | None:
        """Fetch and atomically consume a valid unused password reset token."""
        stmt = select(PasswordResetToken).where(
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        result = await self._session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        update_res = await self._session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.id == record.id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        if (getattr(update_res, "rowcount", 0) or 0) != 1:
            return None
        return record

"""Application service implementing registration, login, rotation, and recovery."""

import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.constants import TOKEN_TYPE_REFRESH
from app.core.exceptions import AuthenticationError, ExternalServiceError, ValidationError
from app.core.logging import get_logger
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_secure_token,
    hash_password,
    hash_token,
    needs_password_rehash,
    verify_password,
)
from app.integrations.email import EmailService
from app.modules.authentication.exceptions import (
    AccountInactiveError,
    AccountLockedError,
    EmailAlreadyRegisteredError,
    InvalidCredentialsError,
    InvalidPasswordResetTokenError,
    InvalidVerificationTokenError,
    RefreshTokenReuseError,
    SessionRevokedError,
)
from app.modules.authentication.repository import AuthRepository
from app.modules.authentication.schemas import (
    AuthenticatedUserResponse,
    AuthSessionResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    RefreshTokenRequest,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    TokenPairResponse,
    VerifyEmailRequest,
)
from app.modules.users.models import User
from app.modules.users.repository import UserRepository

logger = get_logger(__name__)

_MAX_FAILED_LOGINS = 5
_LOCKOUT_MINUTES = 15
_VERIFICATION_EXPIRE_HOURS = 24
_RESET_EXPIRE_MINUTES = 30


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive or aware datetimes into UTC aware datetime."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class AuthService:
    """Handles authentication workflows, session creation, and token rotation."""

    def __init__(
        self,
        session: AsyncSession,
        email_service: EmailService,
        settings: Settings | None = None,
    ) -> None:
        self._session = session
        self._email_service = email_service
        self._settings = settings or get_settings()
        self._user_repo = UserRepository(session)
        self._auth_repo = AuthRepository(session)

    def _to_user_dto(self, user: User) -> AuthenticatedUserResponse:
        full_name = user.profile.full_name if user.profile else ""
        preferred_currency = (
            user.preferences.preferred_currency
            if user.preferences
            else self._settings.DEFAULT_CURRENCY
        )
        return AuthenticatedUserResponse(
            id=user.id,
            email=user.email,
            is_active=user.is_active,
            is_verified=user.is_verified,
            mfa_enabled=user.mfa_enabled,
            role=user.role,
            full_name=full_name,
            preferred_currency=preferred_currency,
            created_at=user.created_at,
            last_login_at=user.last_login_at,
        )

    async def _issue_session_and_tokens(
        self,
        *,
        user: User,
        device_name: str | None,
        user_agent: str | None,
        ip_address: str | None,
    ) -> TokenPairResponse:
        now = datetime.now(UTC)
        refresh_expires = now + timedelta(days=self._settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)

        user_session = await self._auth_repo.create_session(
            user_id=user.id,
            device_name=device_name,
            user_agent=user_agent,
            ip_address=ip_address,
            now=now,
            expires_at=refresh_expires,
        )
        token_family = uuid.uuid4()
        raw_refresh = create_refresh_token(
            user.id,
            session_id=user_session.id,
            token_family=token_family,
            settings=self._settings,
        )
        await self._auth_repo.create_refresh_token(
            user_id=user.id,
            session_id=user_session.id,
            token_hash=hash_token(raw_refresh),
            token_family=token_family,
            expires_at=refresh_expires,
        )
        access_token = create_access_token(
            user.id,
            session_id=user_session.id,
            extra_claims={"role": user.role},
            settings=self._settings,
        )
        return TokenPairResponse(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_in=self._settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            session_id=user_session.id,
        )

    async def register(
        self,
        *,
        payload: RegisterRequest,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> AuthSessionResponse:
        """Register a new user, create default profile/preferences, and send verification email."""
        existing = await self._user_repo.get_by_email(payload.email)
        if existing is not None:
            raise EmailAlreadyRegisteredError()

        pw_hash = hash_password(payload.password)
        user = await self._user_repo.create_user_with_defaults(
            email=payload.email,
            password_hash=pw_hash,
            full_name=payload.full_name,
            preferred_currency=payload.preferred_currency,
            timezone=payload.timezone,
            language=payload.language,
        )

        now = datetime.now(UTC)
        raw_verification_token = generate_secure_token(32)
        await self._auth_repo.create_email_verification_token(
            user_id=user.id,
            token_hash=hash_token(raw_verification_token),
            expires_at=now + timedelta(hours=_VERIFICATION_EXPIRE_HOURS),
            now=now,
        )

        tokens = await self._issue_session_and_tokens(
            user=user,
            device_name="Initial Sign-Up",
            user_agent=user_agent,
            ip_address=ip_address,
        )

        # Send email before committing so unconfigured providers fail closed cleanly
        await self._email_service.send_verification_email(
            to_email=user.email,
            full_name=payload.full_name,
            verification_token=raw_verification_token,
        )

        await self._session.commit()
        loaded_user = await self._user_repo.get_by_id(user.id, with_relations=True)
        assert loaded_user is not None

        return AuthSessionResponse(user=self._to_user_dto(loaded_user), tokens=tokens)

    async def login(
        self,
        *,
        payload: LoginRequest,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> AuthSessionResponse:
        """Authenticate user with Argon2id verification, lockout protection, and token issuance."""
        user = await self._user_repo.get_by_email(payload.email, with_relations=True)
        if user is None:
            # Perform dummy hash verify to mitigate timing side-channel
            verify_password(payload.password, hash_password("dummy-timing-guard-password"))
            raise InvalidCredentialsError()

        now = datetime.now(UTC)
        if not user.is_active:
            raise AccountInactiveError()

        if user.locked_until is not None and _as_utc(user.locked_until) > now:
            raise AccountLockedError()

        if not verify_password(payload.password, user.password_hash):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= _MAX_FAILED_LOGINS:
                user.locked_until = now + timedelta(minutes=_LOCKOUT_MINUTES)
                logger.warning(
                    "Account temporarily locked after failed login attempts",
                    extra={"user_id": str(user.id)},
                )
            await self._session.commit()
            raise InvalidCredentialsError()

        # Successful verification: reset counters and upgrade hash if needed
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now
        if needs_password_rehash(user.password_hash):
            user.password_hash = hash_password(payload.password)

        tokens = await self._issue_session_and_tokens(
            user=user,
            device_name=payload.device_name,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        await self._session.commit()
        return AuthSessionResponse(user=self._to_user_dto(user), tokens=tokens)

    async def refresh_tokens(
        self,
        *,
        payload: RefreshTokenRequest,
    ) -> TokenPairResponse:
        """Rotate refresh token atomically with reuse detection and family revocation."""
        decoded = decode_token(
            payload.refresh_token,
            expected_type=TOKEN_TYPE_REFRESH,
            settings=self._settings,
        )
        try:
            token_user_id = UUID(str(decoded["sub"]))
        except (ValueError, KeyError) as exc:
            raise AuthenticationError("Invalid refresh token subject.") from exc

        token_digest = hash_token(payload.refresh_token)
        stored = await self._auth_repo.get_refresh_token_by_hash_for_update(
            token_hash=token_digest,
            user_id=token_user_id,
        )
        if stored is None:
            raise AuthenticationError("Invalid refresh token.", error_code="invalid_refresh_token")

        now = datetime.now(UTC)

        # Reuse or post-revocation presentation detected -> revoke entire token family!
        if stored.used_at is not None or stored.revoked_at is not None:
            await self._auth_repo.revoke_token_family(
                user_id=token_user_id,
                token_family=stored.token_family,
                revoked_at=now,
                reason="refresh_token_reuse_detected",
            )
            await self._session.commit()
            await self._try_send_security_alert(
                user_id=token_user_id,
                title="Suspicious Session Activity Detected",
                detail=(
                    "A previously used refresh token was submitted again. "
                    "All related device sessions have been revoked for your protection."
                ),
            )
            raise RefreshTokenReuseError()

        if _as_utc(stored.expires_at) <= now:
            await self._auth_repo.revoke_session(
                session_id=stored.session_id,
                user_id=token_user_id,
                revoked_at=now,
                reason="refresh_token_expired",
            )
            await self._session.commit()
            raise AuthenticationError("Refresh token has expired.", error_code="token_expired")

        user = await self._user_repo.get_by_id(token_user_id, with_relations=True)
        if user is None or not user.is_active:
            await self._auth_repo.revoke_all_user_sessions(
                user_id=token_user_id, revoked_at=now, reason="account_inactive"
            )
            await self._session.commit()
            raise AccountInactiveError()

        active_session = await self._auth_repo.get_active_session_for_user(
            session_id=stored.session_id,
            user_id=token_user_id,
            now=now,
        )
        if active_session is None:
            await self._auth_repo.revoke_token_family(
                user_id=token_user_id,
                token_family=stored.token_family,
                revoked_at=now,
                reason="session_revoked",
            )
            await self._session.commit()
            raise SessionRevokedError()

        new_token_id = uuid.uuid4()
        consumed = await self._auth_repo.mark_refresh_token_used_atomically(
            token_id=stored.id,
            user_id=token_user_id,
            used_at=now,
            replaced_by_token_id=new_token_id,
        )
        if not consumed:
            # Concurrent refresh race detected -> revoke family and fail closed
            await self._auth_repo.revoke_token_family(
                user_id=token_user_id,
                token_family=stored.token_family,
                revoked_at=now,
                reason="concurrent_refresh_reuse",
            )
            await self._session.commit()
            raise RefreshTokenReuseError()

        refresh_expires = now + timedelta(days=self._settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)
        new_raw_refresh = create_refresh_token(
            user.id,
            session_id=stored.session_id,
            token_family=stored.token_family,
            settings=self._settings,
        )
        await self._auth_repo.create_refresh_token(
            token_id=new_token_id,
            user_id=user.id,
            session_id=stored.session_id,
            token_hash=hash_token(new_raw_refresh),
            token_family=stored.token_family,
            parent_token_id=stored.id,
            expires_at=refresh_expires,
        )
        await self._auth_repo.touch_session(session_id=stored.session_id, user_id=user.id, now=now)
        await self._session.commit()

        new_access = create_access_token(
            user.id,
            session_id=stored.session_id,
            extra_claims={"role": user.role},
            settings=self._settings,
        )
        return TokenPairResponse(
            access_token=new_access,
            refresh_token=new_raw_refresh,
            expires_in=self._settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            session_id=stored.session_id,
        )

    async def logout(
        self,
        *,
        user_id: UUID,
        current_session_id: UUID | None,
        payload: LogoutRequest | None = None,
    ) -> MessageResponse:
        """Revoke the current session (or refresh-token-bound session owned by user_id)."""
        now = datetime.now(UTC)
        target_session_id = current_session_id

        if payload is not None and payload.refresh_token is not None:
            decoded = decode_token(
                payload.refresh_token,
                expected_type=TOKEN_TYPE_REFRESH,
                settings=self._settings,
            )
            if str(decoded.get("sub")) != str(user_id):
                raise AuthenticationError("Token does not belong to the authenticated user.")
            sid_claim = decoded.get("sid")
            if sid_claim is not None:
                target_session_id = UUID(str(sid_claim))

        if target_session_id is not None:
            await self._auth_repo.revoke_session(
                session_id=target_session_id,
                user_id=user_id,
                revoked_at=now,
                reason="user_logout",
            )
            await self._session.commit()

        return MessageResponse(message="Logged out successfully.")

    async def logout_all(self, *, user_id: UUID) -> MessageResponse:
        """Revoke every active session and refresh token for the authenticated user."""
        await self._auth_repo.revoke_all_user_sessions(
            user_id=user_id,
            revoked_at=datetime.now(UTC),
            reason="user_logout_all",
        )
        await self._session.commit()
        return MessageResponse(message="All active sessions have been logged out.")

    async def verify_email(self, *, payload: VerifyEmailRequest) -> MessageResponse:
        """Verify user's email address using single-use verification token."""
        now = datetime.now(UTC)
        record = await self._auth_repo.consume_email_verification_token(
            token_hash=hash_token(payload.token),
            now=now,
        )
        if record is None:
            raise InvalidVerificationTokenError()

        user = await self._user_repo.get_by_id(record.user_id)
        if user is None:
            raise InvalidVerificationTokenError()

        user.is_verified = True
        user.verified_at = now
        await self._session.commit()
        return MessageResponse(message="Email verified successfully.")

    async def resend_verification(self, *, payload: ResendVerificationRequest) -> MessageResponse:
        """Issue a fresh verification email if an active unverified account exists."""
        generic_msg = MessageResponse(
            message=(
                "If an unverified account exists for this email, a verification link has been sent."
            )
        )
        user = await self._user_repo.get_by_email(payload.email, with_relations=True)
        if user is None or not user.is_active or user.is_verified:
            return generic_msg

        now = datetime.now(UTC)
        raw_token = generate_secure_token(32)
        await self._auth_repo.create_email_verification_token(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=now + timedelta(hours=_VERIFICATION_EXPIRE_HOURS),
            now=now,
        )
        full_name = user.profile.full_name if user.profile else "FinPilot User"
        await self._email_service.send_verification_email(
            to_email=user.email,
            full_name=full_name,
            verification_token=raw_token,
        )
        await self._session.commit()
        return generic_msg

    async def forgot_password(self, *, payload: ForgotPasswordRequest) -> MessageResponse:
        """Create password reset token and deliver email without disclosing account existence."""
        generic_msg = MessageResponse(
            message=(
                "If an account with that email exists, password reset instructions have been sent."
            )
        )
        user = await self._user_repo.get_by_email(payload.email, with_relations=True)
        if user is None or not user.is_active:
            return generic_msg

        now = datetime.now(UTC)
        raw_token = generate_secure_token(32)
        await self._auth_repo.create_password_reset_token(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=now + timedelta(minutes=_RESET_EXPIRE_MINUTES),
            now=now,
        )
        full_name = user.profile.full_name if user.profile else "FinPilot User"
        await self._email_service.send_password_reset_email(
            to_email=user.email,
            full_name=full_name,
            reset_token=raw_token,
        )
        await self._session.commit()
        return generic_msg

    async def reset_password(self, *, payload: ResetPasswordRequest) -> MessageResponse:
        """Reset password using valid single-use reset token and revoke all sessions."""
        now = datetime.now(UTC)
        record = await self._auth_repo.consume_password_reset_token(
            token_hash=hash_token(payload.token),
            now=now,
        )
        if record is None:
            raise InvalidPasswordResetTokenError()

        user = await self._user_repo.get_by_id(record.user_id, with_relations=True)
        if user is None or not user.is_active:
            raise InvalidPasswordResetTokenError()

        user.password_hash = hash_password(payload.new_password)
        user.password_changed_at = now
        user.failed_login_attempts = 0
        user.locked_until = None

        await self._auth_repo.revoke_all_user_sessions(
            user_id=user.id,
            revoked_at=now,
            reason="password_reset",
        )
        await self._session.commit()

        await self._try_send_security_alert(
            user_id=user.id,
            title="Password Reset Completed",
            detail="Your password was reset and all prior sessions were logged out.",
        )
        return MessageResponse(message="Password has been reset successfully.")

    async def change_password(
        self,
        *,
        user_id: UUID,
        payload: ChangePasswordRequest,
    ) -> MessageResponse:
        """Change authenticated user's password after verifying current password."""
        user = await self._user_repo.get_by_id(user_id, with_relations=True)
        if user is None or not user.is_active:
            raise AccountInactiveError()

        if not verify_password(payload.current_password, user.password_hash):
            raise InvalidCredentialsError("Current password is incorrect.")

        if payload.current_password == payload.new_password:
            raise ValidationError("New password must differ from current password.")

        now = datetime.now(UTC)
        user.password_hash = hash_password(payload.new_password)
        user.password_changed_at = now

        await self._auth_repo.revoke_all_user_sessions(
            user_id=user.id,
            revoked_at=now,
            reason="password_changed",
        )
        await self._session.commit()

        await self._try_send_security_alert(
            user_id=user.id,
            title="Password Changed",
            detail="Your account password was changed and active sessions were revoked.",
        )
        return MessageResponse(
            message="Password updated successfully. Please sign in again with your new password."
        )

    async def get_me(self, *, user: User) -> AuthenticatedUserResponse:
        """Return sanitized authenticated user metadata."""
        loaded = await self._user_repo.get_by_id(user.id, with_relations=True)
        if loaded is None:
            raise AccountInactiveError()
        return self._to_user_dto(loaded)

    async def _try_send_security_alert(
        self,
        *,
        user_id: UUID,
        title: str,
        detail: str,
    ) -> None:
        """Send best-effort security alert if user opted in and provider succeeds."""
        user = await self._user_repo.get_by_id(user_id, with_relations=True)
        if user is None:
            return
        if user.preferences is not None and not user.preferences.security_alerts_enabled:
            return
        full_name = user.profile.full_name if user.profile else "FinPilot User"
        try:
            await self._email_service.send_security_notification(
                to_email=user.email,
                full_name=full_name,
                event_title=title,
                event_detail=detail,
            )
        except ExternalServiceError as exc:
            logger.warning(
                "Security alert email delivery failed",
                extra={"user_id": str(user_id), "error": exc.message},
            )

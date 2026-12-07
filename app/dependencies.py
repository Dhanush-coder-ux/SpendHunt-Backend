"""FastAPI dependency injection providers including auth and rate limiting."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.constants import TOKEN_TYPE_ACCESS
from app.core.exceptions import AuthenticationError
from app.core.logging import user_id_ctx
from app.core.rate_limiter import RateLimiter
from app.core.redis_client import redis_manager
from app.core.security import decode_token
from app.database.session import db_manager
from app.integrations.email import EmailProvider, EmailService, get_email_provider
from app.modules.authentication.exceptions import AccountInactiveError, SessionRevokedError
from app.modules.authentication.repository import AuthRepository
from app.modules.users.models import User
from app.modules.users.repository import UserRepository

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class AuthContext:
    """Verified authentication identity derived exclusively from JWT + active DB session."""

    user: User
    session_id: UUID | None


def get_app_settings() -> Settings:
    """Provide cached application settings."""
    return get_settings()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Provide scoped async SQLAlchemy session per request."""
    async for session in db_manager.get_session():
        yield session


def get_redis() -> Redis:
    """Provide shared async Redis client."""
    return redis_manager.client


def get_email_service(
    settings: Settings = Depends(get_app_settings),
) -> EmailService:
    """Construct EmailService from configured EmailProvider."""
    provider: EmailProvider = get_email_provider(settings)
    return EmailService(provider=provider)


def get_rate_limiter(redis_client: Redis = Depends(get_redis)) -> RateLimiter:
    """Provide Redis-backed rate limiter."""
    return RateLimiter(redis_client)


def rate_limit(
    *,
    scope: str,
    limit: int,
    window_seconds: int,
) -> Callable[[Request, RateLimiter], Awaitable[None]]:
    """Build a reusable FastAPI rate-limit dependency keyed by client IP and scope."""

    async def _dependency(
        request: Request,
        limiter: RateLimiter = Depends(get_rate_limiter),
    ) -> None:
        client_host = request.client.host if request.client else "unknown"
        await limiter.check_rate_limit(
            key=f"{scope}:{client_host}",
            limit=limit,
            window_seconds=window_seconds,
        )

    return _dependency


async def get_current_auth_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthContext:
    """Validate Bearer JWT, confirm active user and active session, and return AuthContext."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Authentication credentials were not provided.")

    payload = decode_token(
        credentials.credentials,
        expected_type=TOKEN_TYPE_ACCESS,
        settings=settings,
    )

    try:
        user_id = UUID(str(payload["sub"]))
    except (ValueError, KeyError) as exc:
        raise AuthenticationError("Invalid user identifier in token.") from exc

    session_id: UUID | None = None
    if "sid" in payload and payload["sid"] is not None:
        try:
            session_id = UUID(str(payload["sid"]))
        except ValueError as exc:
            raise AuthenticationError("Invalid session identifier in token.") from exc

    user_repo = UserRepository(db)
    user = await user_repo.get_by_id(user_id, with_relations=True)
    if user is None or not user.is_active:
        raise AccountInactiveError()

    if session_id is not None:
        auth_repo = AuthRepository(db)
        active_session = await auth_repo.get_active_session_for_user(
            session_id=session_id,
            user_id=user.id,
            now=datetime.now(UTC),
        )
        if active_session is None:
            raise SessionRevokedError()

    user_id_ctx.set(str(user.id))
    return AuthContext(user=user, session_id=session_id)


async def get_current_user(
    auth: AuthContext = Depends(get_current_auth_context),
) -> User:
    """Return strictly verified active User from AuthContext."""
    return auth.user

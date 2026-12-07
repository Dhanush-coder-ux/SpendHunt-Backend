"""Cryptographic utilities: Argon2 password hashing, JWT tokens, and SHA-256 token digests."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.config import Settings, get_settings
from app.core.constants import TOKEN_TYPE_ACCESS, TOKEN_TYPE_REFRESH
from app.core.exceptions import AuthenticationError

_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2 hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False


def needs_password_rehash(password_hash: str) -> bool:
    """Return True if stored Argon2 hash parameters are outdated."""
    return _password_hasher.check_needs_rehash(password_hash)


def hash_token(raw_token: str) -> str:
    """Compute SHA-256 digest for storing refresh/reset tokens safely."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_secure_token(nbytes: int = 32) -> str:
    """Generate a URL-safe cryptographically random token."""
    return secrets.token_urlsafe(nbytes)


def create_access_token(
    subject: str | UUID,
    *,
    session_id: str | UUID | None = None,
    extra_claims: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> str:
    """Create a short-lived signed JWT access token."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=cfg.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": TOKEN_TYPE_ACCESS,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "jti": secrets.token_hex(16),
    }
    if session_id is not None:
        payload["sid"] = str(session_id)
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(
        payload,
        cfg.JWT_SECRET_KEY.get_secret_value(),
        algorithm=cfg.JWT_ALGORITHM,
    )


def create_refresh_token(
    subject: str | UUID,
    *,
    session_id: str | UUID,
    token_family: str | UUID,
    settings: Settings | None = None,
) -> str:
    """Create a signed JWT refresh token bound to a session and rotation family."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expire = now + timedelta(days=cfg.JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": TOKEN_TYPE_REFRESH,
        "sid": str(session_id),
        "fam": str(token_family),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "jti": secrets.token_hex(16),
    }
    return jwt.encode(
        payload,
        cfg.JWT_SECRET_KEY.get_secret_value(),
        algorithm=cfg.JWT_ALGORITHM,
    )


def decode_token(
    token: str,
    *,
    expected_type: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Verify JWT signature, expiry, and expected token type."""
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            cfg.JWT_SECRET_KEY.get_secret_value(),
            algorithms=[cfg.JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired.", error_code="token_expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError(
            "Invalid authentication token.", error_code="invalid_token"
        ) from exc

    if expected_type is not None and payload.get("type") != expected_type:
        raise AuthenticationError("Invalid token type.", error_code="invalid_token_type")

    if not isinstance(payload, dict):
        raise AuthenticationError("Malformed token payload.", error_code="invalid_token")
    return payload

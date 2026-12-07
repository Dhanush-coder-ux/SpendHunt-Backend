"""Unit tests for configuration validation, logging redaction, and security helpers."""

import json
import logging

import pytest

from app.config import Settings
from app.core.constants import TOKEN_TYPE_ACCESS, TOKEN_TYPE_REFRESH
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.logging import StructuredJSONFormatter, redact_sensitive_data
from app.core.permissions import assert_tenant_ownership
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)


def test_production_settings_reject_placeholder_secret() -> None:
    """Production environment must forbid placeholder JWT secret keys."""
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(
            APP_ENV="production",
            DEBUG=False,
            JWT_SECRET_KEY="replace_with_a_strong_random_secret_at_least_32_bytes",
        )


def test_production_settings_reject_debug_true() -> None:
    """Production environment must forbid DEBUG=True."""
    with pytest.raises(ValueError, match="DEBUG"):
        Settings(
            APP_ENV="production",
            DEBUG=True,
            JWT_SECRET_KEY="a-very-strong-random-production-secret-key-value-here",
        )


def test_currency_normalization() -> None:
    """Currency code is normalized to uppercase ISO 4217."""
    settings = Settings(DEFAULT_CURRENCY="inr")
    assert settings.DEFAULT_CURRENCY == "INR"


def test_argon2_password_hashing_and_verification() -> None:
    """Argon2id hashes passwords uniquely and verifies accurately."""
    hashed = hash_password("StrongFintechPass!2026")
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongFintechPass!2026", hashed) is True
    assert verify_password("WrongPassword", hashed) is False


def test_jwt_access_and_refresh_tokens_roundtrip() -> None:
    """Access and refresh tokens validate type and claims cleanly."""
    import uuid

    cfg = Settings(
        APP_ENV="test",
        JWT_SECRET_KEY="super-secure-test-secret-key-at-least-thirty-two-bytes",
    )
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    family_id = uuid.uuid4()

    access = create_access_token(user_id, session_id=session_id, settings=cfg)
    refresh = create_refresh_token(
        user_id, session_id=session_id, token_family=family_id, settings=cfg
    )

    access_payload = decode_token(access, expected_type=TOKEN_TYPE_ACCESS, settings=cfg)
    assert access_payload["sub"] == str(user_id)
    assert access_payload["sid"] == str(session_id)

    refresh_payload = decode_token(refresh, expected_type=TOKEN_TYPE_REFRESH, settings=cfg)
    assert refresh_payload["fam"] == str(family_id)

    with pytest.raises(AuthenticationError):
        decode_token(access, expected_type=TOKEN_TYPE_REFRESH, settings=cfg)


def test_hash_token_deterministic_sha256() -> None:
    """Refresh tokens are stored as irreversible SHA-256 digests."""
    digest1 = hash_token("sample-refresh-token")
    digest2 = hash_token("sample-refresh-token")
    assert digest1 == digest2
    assert len(digest1) == 64


def test_tenant_ownership_guard_blocks_cross_user_access() -> None:
    """IDOR guard allows owner and denies mismatched user UUIDs."""
    import uuid

    owner = uuid.uuid4()
    other = uuid.uuid4()
    assert_tenant_ownership(owner, owner)
    with pytest.raises(AuthorizationError):
        assert_tenant_ownership(owner, other)


def test_structured_logging_redacts_sensitive_fields() -> None:
    """Sensitive fields and Bearer tokens are masked in structured JSON logs."""
    raw = {
        "email": "user@example.com",
        "password": "my-secret-password",
        "nested": {"access_token": "abc.def.ghi", "amount": "1500.00"},
    }
    redacted = redact_sensitive_data(raw)
    assert redacted["password"] == "[REDACTED]"
    assert redacted["nested"]["access_token"] == "[REDACTED]"
    assert redacted["nested"]["amount"] == "1500.00"

    formatter = StructuredJSONFormatter()
    record = logging.LogRecord(
        name="test.logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Authorization header Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig",
        args=(),
        exc_info=None,
    )
    formatted = json.loads(formatter.format(record))
    assert "eyJhbGciOiJIUzI1NiJ9" not in formatted["message"]
    assert "Bearer [REDACTED]" in formatted["message"]

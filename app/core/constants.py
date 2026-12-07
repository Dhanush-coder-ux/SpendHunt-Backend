"""Application-wide constants and domain standards."""

from decimal import Decimal

# Financial & Currency Standards
DEFAULT_CURRENCY = "INR"
SUPPORTED_CURRENCIES = frozenset({"INR", "USD", "EUR", "GBP", "AED", "SGD"})
MONEY_QUANTIZE = Decimal("0.01")
RATE_QUANTIZE = Decimal("0.0001")

# HTTP & Tracing Headers
REQUEST_ID_HEADER = "X-Request-ID"
CORRELATION_ID_HEADER = "X-Correlation-ID"
IDEMPOTENCY_KEY_HEADER = "Idempotency-Key"

# Token Types
TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_REFRESH = "refresh"

# Pagination Defaults
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100

# Sensitive keys redacted from structured logs
SENSITIVE_LOG_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "current_password",
        "new_password",
        "token",
        "access_token",
        "refresh_token",
        "authorization",
        "secret",
        "secret_key",
        "jwt_secret_key",
        "api_key",
        "gemini_api_key",
        "cvv",
        "pin",
    }
)

"""Domain exceptions for AI provider calls, quotas, timeouts, and safety checks."""

from app.core.exceptions import (
    ExternalServiceError,
    FinPilotError,
    RateLimitExceededError,
    ValidationError,
)


class AIError(FinPilotError):
    """Base error for AI orchestration failures."""

    status_code = 500
    error_code = "ai_error"


class AIProviderUnavailableError(ExternalServiceError):
    """Raised when the configured LLM provider is missing credentials or unreachable."""

    error_code = "ai_provider_unavailable"


class AIQuotaExceededError(RateLimitExceededError):
    """Raised when the upstream LLM provider returns a quota / 429 rate-limit response."""

    error_code = "ai_quota_exceeded"


class AITimeoutError(ExternalServiceError):
    """Raised when an LLM or financial tool invocation exceeds configured timeout bounds."""

    error_code = "ai_timeout"


class AIValidationError(ValidationError):
    """Raised when AI input/output fails safety or schema constraints."""

    error_code = "ai_validation_error"

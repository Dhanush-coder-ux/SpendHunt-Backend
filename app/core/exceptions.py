"""Structured domain and HTTP exception hierarchy."""

from typing import Any


class FinPilotError(Exception):
    """Base exception for all FinPilot AI backend domain and application errors."""

    status_code: int = 500
    error_code: str = "internal_error"
    message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        error_code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | list[Any] | None = None,
    ) -> None:
        self.message = message or self.message
        if error_code is not None:
            self.error_code = error_code
        if status_code is not None:
            self.status_code = status_code
        self.details = details
        super().__init__(self.message)


class ValidationError(FinPilotError):
    """Raised when input or domain invariants fail validation."""

    status_code = 422
    error_code = "validation_error"
    message = "Validation failed."


class AuthenticationError(FinPilotError):
    """Raised when authentication credentials or tokens are invalid."""

    status_code = 401
    error_code = "authentication_failed"
    message = "Could not validate credentials."


class AuthorizationError(FinPilotError):
    """Raised when an authenticated user lacks permission for a resource or action."""

    status_code = 403
    error_code = "forbidden"
    message = "You do not have permission to perform this action."


class NotFoundError(FinPilotError):
    """Raised when a requested resource does not exist or is outside tenant scope."""

    status_code = 404
    error_code = "not_found"
    message = "Resource not found."


class ConflictError(FinPilotError):
    """Raised on duplicate records, idempotency conflicts, or optimistic lock conflicts."""

    status_code = 409
    error_code = "conflict"
    message = "Resource conflict."


class RateLimitExceededError(FinPilotError):
    """Raised when a user or client exceeds allowed request rate."""

    status_code = 429
    error_code = "rate_limit_exceeded"
    message = "Rate limit exceeded. Please try again later."


class FinancialIntegrityError(FinPilotError):
    """Raised when a financial rule (balance, ledger balance, currency) is violated."""

    status_code = 400
    error_code = "financial_integrity_error"
    message = "Operation violates financial integrity constraints."


class ExternalServiceError(FinPilotError):
    """Raised when a downstream integration or AI provider fails or times out."""

    status_code = 502
    error_code = "external_service_error"
    message = "External service is temporarily unavailable."

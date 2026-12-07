"""Domain exceptions for investment portfolio tracking."""

from app.core.exceptions import (
    ConflictError,
    ExternalServiceError,
    FinancialIntegrityError,
    NotFoundError,
    ValidationError,
)


class InvestmentNotFoundError(NotFoundError):
    """Raised when an investment holding does not exist or is not owned by the user."""

    error_code = "INVESTMENT_NOT_FOUND"


class InvestmentValidationError(ValidationError):
    """Raised when investment input parameters violate domain rules."""

    error_code = "INVESTMENT_VALIDATION_ERROR"


class InvestmentQuantityError(FinancialIntegrityError):
    """Raised when attempting to sell more units than currently held."""

    error_code = "INSUFFICIENT_INVESTMENT_QUANTITY"


class InvestmentConflictError(ConflictError):
    """Raised when an investment operation conflicts with idempotency or state rules."""

    error_code = "INVESTMENT_CONFLICT"


class MarketDataUnavailableError(ExternalServiceError):
    """Raised when live market pricing is requested but no provider is configured/reachable."""

    error_code = "MARKET_DATA_UNAVAILABLE"

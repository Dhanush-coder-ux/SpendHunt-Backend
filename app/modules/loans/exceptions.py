"""Domain exceptions for loan and EMI management."""

from app.core.exceptions import (
    ConflictError,
    FinancialIntegrityError,
    NotFoundError,
    ValidationError,
)


class LoanNotFoundError(NotFoundError):
    """Raised when a loan or installment does not exist or is not owned by the user."""

    error_code = "LOAN_NOT_FOUND"


class LoanValidationError(ValidationError):
    """Raised when loan creation or payment input parameters are invalid."""

    error_code = "LOAN_VALIDATION_ERROR"


class LoanStateError(FinancialIntegrityError):
    """Raised when attempting an invalid state transition or paying off a closed loan."""

    error_code = "LOAN_INVALID_STATE"


class LoanConflictError(ConflictError):
    """Raised when a loan operation violates idempotency or uniqueness rules."""

    error_code = "LOAN_CONFLICT"

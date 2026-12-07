"""Transaction and transfer domain exceptions."""

from app.core.exceptions import (
    ConflictError,
    FinancialIntegrityError,
    NotFoundError,
    ValidationError,
)


class TransactionNotFoundError(NotFoundError):
    """Raised when a transaction does not exist for the authenticated user."""

    error_code = "transaction_not_found"
    message = "Transaction not found."


class TransactionAlreadyReversedError(ConflictError):
    """Raised when attempting to modify or reverse an already-reversed transaction."""

    error_code = "transaction_already_reversed"
    message = "Transaction has already been reversed."


class InvalidTransferAccountsError(ValidationError):
    """Raised when transfer source and destination accounts are identical."""

    error_code = "invalid_transfer_accounts"
    message = "Source and destination accounts must be different."


class CategoryTypeMismatchError(FinancialIntegrityError):
    """Raised when transaction type conflicts with selected category type."""

    error_code = "category_type_mismatch"
    message = "Selected category type does not match the transaction type."

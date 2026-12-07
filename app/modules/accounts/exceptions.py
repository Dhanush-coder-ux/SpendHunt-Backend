"""Financial account domain exceptions."""

from app.core.exceptions import ConflictError, FinancialIntegrityError, NotFoundError


class AccountNotFoundError(NotFoundError):
    """Raised when an account does not exist or is not owned by the user."""

    error_code = "account_not_found"
    message = "Financial account not found."


class AccountHasHistoryError(ConflictError):
    """Raised when attempting to delete an account with existing financial history."""

    error_code = "account_has_financial_history"
    message = "Account has financial history and cannot be deleted. Archive it instead."


class AccountInactiveOrArchivedError(FinancialIntegrityError):
    """Raised when attempting to post transactions against an archived or closed account."""

    error_code = "account_not_active"
    message = "Financial account is not active."


class InsufficientBalanceError(FinancialIntegrityError):
    """Raised when an asset account has insufficient funds for an expense or transfer."""

    error_code = "insufficient_balance"
    message = "Insufficient available balance in the source account."


class CurrencyMismatchError(FinancialIntegrityError):
    """Raised when transaction or transfer currency mismatches account currency."""

    error_code = "currency_mismatch"
    message = "Account currencies do not match for this operation."

"""Domain exceptions for recurring subscriptions and payment schedules."""

from app.core.exceptions import FinancialIntegrityError, NotFoundError, ValidationError


class SubscriptionNotFoundError(NotFoundError):
    """Raised when a subscription does not exist or is not owned by the user."""

    error_code = "SUBSCRIPTION_NOT_FOUND"


class SubscriptionValidationError(ValidationError):
    """Raised when subscription recurrence rules or parameters are invalid."""

    error_code = "SUBSCRIPTION_VALIDATION_ERROR"


class SubscriptionStateError(FinancialIntegrityError):
    """Raised when attempting an invalid lifecycle state transition on a subscription."""

    error_code = "SUBSCRIPTION_INVALID_STATE"

"""Domain exceptions for rule-based financial insights."""

from app.core.exceptions import NotFoundError


class InsightNotFoundError(NotFoundError):
    """Raised when a financial insight does not exist or belongs to another user."""

    error_code = "INSIGHT_NOT_FOUND"

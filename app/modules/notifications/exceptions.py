"""Domain exceptions for persistent user notifications."""

from app.core.exceptions import NotFoundError


class NotificationNotFoundError(NotFoundError):
    """Raised when a notification does not exist or belongs to another user."""

    error_code = "NOTIFICATION_NOT_FOUND"

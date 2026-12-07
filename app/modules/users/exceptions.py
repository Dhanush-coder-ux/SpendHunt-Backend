"""User domain exceptions."""

from app.core.exceptions import NotFoundError, ValidationError


class UserNotFoundError(NotFoundError):
    """Raised when the user or profile record cannot be found."""

    error_code = "user_not_found"
    message = "User account was not found."


class InvalidPreferenceError(ValidationError):
    """Raised when preference values fail domain validation."""

    error_code = "invalid_preference"
    message = "Invalid user preference value."

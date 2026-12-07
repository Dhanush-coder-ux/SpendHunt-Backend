"""Authentication domain exceptions."""

from app.core.exceptions import AuthenticationError, ConflictError, NotFoundError, ValidationError


class EmailAlreadyRegisteredError(ConflictError):
    """Raised when registering with an email already in use."""

    error_code = "email_already_registered"
    message = "An account with this email address already exists."


class InvalidCredentialsError(AuthenticationError):
    """Raised on wrong email or password without revealing which field failed."""

    error_code = "invalid_credentials"
    message = "Invalid email or password."


class AccountLockedError(AuthenticationError):
    """Raised when account is temporarily locked due to repeated failed logins."""

    status_code = 423
    error_code = "account_locked"
    message = "Account is temporarily locked due to multiple failed login attempts."


class AccountInactiveError(AuthenticationError):
    """Raised when an account is deactivated."""

    error_code = "account_inactive"
    message = "This account has been deactivated."


class RefreshTokenReuseError(AuthenticationError):
    """Raised when a previously rotated/revoked refresh token is presented again."""

    error_code = "refresh_token_reused"
    message = "Refresh token reuse detected. All sessions in this token family have been revoked."


class SessionRevokedError(AuthenticationError):
    """Raised when the session tied to an access or refresh token has been revoked."""

    error_code = "session_revoked"
    message = "Session has been revoked or expired."


class SessionNotFoundError(NotFoundError):
    """Raised when a target session does not exist for the authenticated user."""

    error_code = "session_not_found"
    message = "Session not found."


class InvalidVerificationTokenError(ValidationError):
    """Raised when an email verification token is invalid, expired, or already used."""

    error_code = "invalid_verification_token"
    message = "Verification token is invalid or has expired."


class InvalidPasswordResetTokenError(ValidationError):
    """Raised when a password reset token is invalid, expired, or already used."""

    error_code = "invalid_password_reset_token"
    message = "Password reset token is invalid or has expired."

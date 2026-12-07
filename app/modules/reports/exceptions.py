"""Domain exceptions for financial reporting and file downloads."""

from app.core.exceptions import ConflictError, NotFoundError, ValidationError


class ReportNotFoundError(NotFoundError):
    """Raised when a report does not exist or is not owned by the authenticated user."""

    error_code = "REPORT_NOT_FOUND"


class ReportNotReadyError(ConflictError):
    """Raised when attempting to download a report that is not yet completed."""

    error_code = "REPORT_NOT_READY"


class ReportValidationError(ValidationError):
    """Raised when report parameters or artifact paths fail validation."""

    error_code = "REPORT_VALIDATION_ERROR"

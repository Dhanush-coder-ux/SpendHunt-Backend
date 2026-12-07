"""Category domain exceptions."""

from app.core.exceptions import AuthorizationError, ConflictError, NotFoundError


class CategoryNotFoundError(NotFoundError):
    """Raised when a requested category does not exist for the user."""

    error_code = "category_not_found"
    message = "Transaction category not found."


class SystemCategoryImmutableError(AuthorizationError):
    """Raised when attempting to modify or delete a global system category."""

    error_code = "system_category_immutable"
    message = "Global system categories cannot be modified or deleted."


class DuplicateCategoryError(ConflictError):
    """Raised when creating/renaming a duplicate category of the same type."""

    error_code = "duplicate_category"
    message = "A category with this name and type already exists."

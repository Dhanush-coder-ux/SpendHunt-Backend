"""Budget domain exceptions."""

from app.core.exceptions import ConflictError, NotFoundError, ValidationError


class BudgetNotFoundError(NotFoundError):
    """Raised when a budget does not exist for the authenticated user."""

    error_code = "budget_not_found"
    message = "Budget not found."


class BudgetAllocationNotFoundError(NotFoundError):
    """Raised when a budget category allocation does not exist."""

    error_code = "budget_allocation_not_found"
    message = "Budget category allocation not found."


class DuplicateBudgetCategoryError(ConflictError):
    """Raised when adding the same category twice to one budget."""

    error_code = "duplicate_budget_category"
    message = "This category is already allocated in the budget."


class BudgetAllocationExceedsTotalError(ValidationError):
    """Raised when category allocations exceed budget total_amount."""

    error_code = "budget_allocation_exceeds_total"
    message = "Sum of category allocations cannot exceed the budget total amount."

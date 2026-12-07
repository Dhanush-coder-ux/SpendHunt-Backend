"""Savings goal domain exceptions."""

from app.core.exceptions import FinancialIntegrityError, NotFoundError


class SavingsGoalNotFoundError(NotFoundError):
    """Raised when a savings goal does not exist for the authenticated user."""

    error_code = "savings_goal_not_found"
    message = "Savings goal not found."


class ContributionLimitExceededError(FinancialIntegrityError):
    """Raised when a withdrawal exceeds saved goal balance or violates goal limits."""

    error_code = "contribution_limit_exceeded"
    message = "Contribution or withdrawal exceeds configured goal limits."

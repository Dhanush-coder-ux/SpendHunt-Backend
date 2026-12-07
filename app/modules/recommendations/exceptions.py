"""Domain exceptions for Milestone 8 recommendations, simulations, and action plans."""

from app.core.exceptions import NotFoundError, ValidationError


class RecommendationNotFoundError(NotFoundError):
    """Raised when a recommendation does not exist or belongs to another user."""

    error_code = "recommendation_not_found"
    message = "Financial recommendation not found."


class ScenarioNotFoundError(NotFoundError):
    """Raised when a simulated financial scenario is missing or belongs to another user."""

    error_code = "scenario_not_found"
    message = "Financial simulation scenario not found."


class ActionPlanNotFoundError(NotFoundError):
    """Raised when an action plan is missing or belongs to another user."""

    error_code = "action_plan_not_found"
    message = "Financial action plan not found."


class ActionItemNotFoundError(NotFoundError):
    """Raised when an action item is missing or belongs to another user."""

    error_code = "action_item_not_found"
    message = "Financial action item not found."


class SimulationValidationError(ValidationError):
    """Raised when simulation parameters violate financial or horizon invariants."""

    error_code = "simulation_validation_error"

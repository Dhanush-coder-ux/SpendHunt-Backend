"""Domain exceptions for AI conversations, approvals, and safety boundaries."""

from app.core.exceptions import ConflictError, NotFoundError, ValidationError


class ConversationNotFoundError(NotFoundError):
    """Raised when an AI conversation does not exist or belongs to another user."""

    error_code = "AI_CONVERSATION_NOT_FOUND"


class ActionProposalNotFoundError(NotFoundError):
    """Raised when a proposed AI action does not exist or belongs to another user."""

    error_code = "AI_ACTION_NOT_FOUND"


class ActionProposalStateError(ConflictError):
    """Raised when approving or rejecting an already processed AI action."""

    error_code = "AI_ACTION_INVALID_STATE"


class ActionProposalValidationError(ValidationError):
    """Raised when proposed AI action payload fails domain validation."""

    error_code = "AI_ACTION_INVALID_PAYLOAD"

"""Pydantic v2 request and response schemas for AI chat, streaming, conversations, and approvals."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import SUPPORTED_CURRENCIES

ConversationStatusLiteral = Literal["active", "archived"]
MessageRoleLiteral = Literal["user", "assistant", "system"]
ActionTypeLiteral = Literal[
    "create_budget",
    "create_savings_goal",
    "update_savings_goal",
    "create_transaction",
    "update_preferences",
]
ActionStatusLiteral = Literal[
    "pending",
    "approved",
    "rejected",
    "executed",
    "failed",
    "expired",
]


class ConversationCreateRequest(BaseModel):
    """Create a new AI conversation thread."""

    title: str = Field(default="Financial Assistant Chat", min_length=1, max_length=160)

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Conversation title must not be blank.")
        return cleaned


class ConversationUpdateRequest(BaseModel):
    """Rename or archive/reactivate an AI conversation."""

    title: str | None = Field(default=None, min_length=1, max_length=160)
    status: ConversationStatusLiteral | None = None

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Conversation title must not be blank.")
        return cleaned


class ConversationResponse(BaseModel):
    """Serialized AI conversation summary."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    title: str
    status: ConversationStatusLiteral
    last_message_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AIMessageResponse(BaseModel):
    """Serialized conversation message."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    user_id: UUID
    role: MessageRoleLiteral
    content: str
    intent: str | None = None
    agent_name: str | None = None
    confidence: float | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AIChatRequest(BaseModel):
    """Authenticated user prompt submitted to /api/v1/ai/chat or /chat/stream."""

    message: str = Field(..., min_length=1, max_length=4000)
    conversation_id: UUID | None = None
    currency: str = Field(default="INR", min_length=3, max_length=3)
    document_ids: list[UUID] | None = Field(default=None, max_length=10)

    @field_validator("message")
    @classmethod
    def clean_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        code = value.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency code '{code}'.")
        return code


class AIProposedActionResponse(BaseModel):
    """Serialized human-in-the-loop proposed financial mutation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    message_id: UUID | None = None
    user_id: UUID
    action_type: ActionTypeLiteral
    title: str
    description: str
    payload_json: dict[str, Any]
    status: ActionStatusLiteral
    reviewed_at: datetime | None = None
    executed_entity_id: UUID | None = None
    execution_result_json: dict[str, Any] | None = None
    error_message: str | None = None
    created_at: datetime


class AIChatResponse(BaseModel):
    """Structured predictable response returned by POST /api/v1/ai/chat."""

    conversation_id: UUID
    message_id: UUID
    response: str
    intent: str
    agent: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    data: dict[str, Any] | None = None
    citations: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    proposed_action: AIProposedActionResponse | None = None
    execution_status: str = "completed"
    created_at: datetime


class ActionDecisionRequest(BaseModel):
    """Optional audit note attached when approving or rejecting an AI proposal."""

    reason: str | None = Field(default=None, max_length=500)

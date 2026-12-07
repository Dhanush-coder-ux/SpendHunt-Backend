"""Strongly typed LangGraph state definition for FinPilot multi-agent orchestration."""

from typing import Any, TypedDict


class FinPilotGraphState(TypedDict, total=False):
    """Typed state passed across LangGraph StateGraph nodes."""

    authenticated_user_id: str
    conversation_id: str
    currency: str
    user_message: str
    recent_history: list[dict[str, str]]
    attached_document_ids: list[str]
    detected_intent: str
    selected_agent: str
    routing_confidence: float
    tool_results: dict[str, Any]
    tools_called: list[str]
    response: str
    structured_data: dict[str, Any] | None
    citations_or_data_references: list[str]
    suggestions: list[str]
    requires_approval: bool
    proposed_action_spec: dict[str, Any] | None
    execution_status: str
    usage_metrics: dict[str, Any]
    blocked_reason: str | None

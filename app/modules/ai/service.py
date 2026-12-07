"""AI Application Service for conversations, LangGraph agents, SSE streaming, and logs."""

import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.ai import LLMProvider, get_llm_provider
from app.core.logging import get_logger
from app.modules.ai.approval_service import AIApprovalService
from app.modules.ai.conversation_service import AIConversationService
from app.modules.ai.models import AIUsageLog
from app.modules.ai.repository import AIRepository
from app.modules.ai.schemas import (
    ActionTypeLiteral,
    AIChatRequest,
    AIChatResponse,
    AIProposedActionResponse,
)
from app.modules.ai_agents.graph import build_finpilot_graph
from app.modules.ai_agents.memory import LangGraphCheckpointerManager, build_thread_config
from app.modules.ai_agents.tools.financial_tools import (
    FinancialToolContext,
    build_user_scoped_tools,
)

logger = get_logger(__name__)


def _format_sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


class AIApplicationService:
    """Application facade orchestrating persistent chat, LangGraph workflows, and safety logging."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        settings: Settings | None = None,
        llm_provider: LLMProvider | None = None,
        checkpointer_manager: LangGraphCheckpointerManager | None = None,
    ) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._llm = llm_provider or get_llm_provider(self._settings)
        self._checkpointer_mgr = checkpointer_manager or LangGraphCheckpointerManager(
            self._settings
        )
        self._repo = AIRepository(session)
        self._conv_service = AIConversationService(session)
        self._approval_service = AIApprovalService(session)

    async def chat(
        self,
        *,
        user_id: UUID,
        payload: AIChatRequest,
        idempotency_key: str | None = None,
    ) -> AIChatResponse:
        """Execute a complete authenticated AI turn and persist messages & usage logs."""
        started = time.perf_counter()

        # Retry deduplication BEFORE creating a new conversation so retries on
        # initial turns (conversation_id=None) never create orphan conversations.
        if idempotency_key:
            existing_reply = await self._repo.get_latest_message_by_client_key(
                conversation_id=payload.conversation_id,
                user_id=user_id,
                client_request_id=idempotency_key,
            )
            if existing_reply is not None:
                meta = existing_reply.metadata_json
                return AIChatResponse(
                    conversation_id=existing_reply.conversation_id,
                    message_id=existing_reply.id,
                    response=existing_reply.content,
                    intent=existing_reply.intent or "general_finance",
                    agent=existing_reply.agent_name or "general_agent",
                    confidence=float(existing_reply.confidence or 0.8),
                    data=meta.get("data"),
                    citations=meta.get("citations", []),
                    suggestions=meta.get("suggestions", []),
                    requires_approval=bool(meta.get("requires_approval", False)),
                    proposed_action=None,
                    execution_status="idempotent_replay",
                    created_at=existing_reply.created_at,
                )

        conv = await self._conv_service.get_or_create_conversation(
            user_id=user_id,
            conversation_id=payload.conversation_id,
            initial_message=payload.message,
        )

        recent_msgs = await self._repo.get_recent_messages(
            conversation_id=conv.id,
            user_id=user_id,
            limit=self._settings.AI_MAX_HISTORY_MESSAGES,
        )
        bounded_history = [{"role": m.role, "content": m.content} for m in recent_msgs]

        attached_doc_ids: list[str] = []
        if payload.document_ids:
            from app.modules.rag.repository import RAGRepository

            rag_repo = RAGRepository(self._session)
            for doc_id in payload.document_ids:
                owned_doc = await rag_repo.get_user_document(document_id=doc_id, user_id=user_id)
                if owned_doc is not None:
                    attached_doc_ids.append(str(owned_doc.id))

        # Persist user message first inside transaction
        await self._repo.add_message(
            conversation_id=conv.id,
            user_id=user_id,
            role="user",
            content=payload.message,
            metadata_json={"document_ids": attached_doc_ids} if attached_doc_ids else {},
        )

        tool_ctx = FinancialToolContext(
            session=self._session,
            user_id=user_id,
            default_currency=payload.currency,
            timeout_seconds=float(self._settings.AI_TOOL_TIMEOUT_SECONDS),
        )
        all_tools = build_user_scoped_tools(tool_ctx, include_rag=True, include_m8=True)

        initial_state = {
            "authenticated_user_id": str(user_id),
            "conversation_id": str(conv.id),
            "currency": payload.currency,
            "user_message": payload.message,
            "recent_history": bounded_history,
            "attached_document_ids": attached_doc_ids,
        }

        try:
            async with self._checkpointer_mgr.checkpointer_context() as checkpointer:
                graph = build_finpilot_graph(
                    all_tools=all_tools,
                    llm_provider=self._llm,
                    checkpointer=checkpointer,
                )
                thread_cfg = build_thread_config(user_id=user_id, conversation_id=conv.id)
                final_state = await graph.ainvoke(initial_state, config=thread_cfg)
        finally:
            await self._checkpointer_mgr.close()

        detected_intent = str(final_state.get("detected_intent", "general_finance"))
        selected_agent = str(final_state.get("selected_agent", "general_agent"))
        confidence = float(final_state.get("routing_confidence", 0.8))
        response_text = str(final_state.get("response", ""))
        structured_data = final_state.get("structured_data")
        citations = list(final_state.get("citations_or_data_references", []))
        suggestions = list(final_state.get("suggestions", []))
        requires_approval = bool(final_state.get("requires_approval", False))
        exec_status = str(final_state.get("execution_status", "completed"))
        usage = final_state.get("usage_metrics", {})

        assistant_msg = await self._repo.add_message(
            conversation_id=conv.id,
            user_id=user_id,
            role="assistant",
            content=response_text,
            intent=detected_intent,
            agent_name=selected_agent,
            confidence=confidence,
            metadata_json={
                "data": structured_data,
                "citations": citations,
                "suggestions": suggestions,
                "requires_approval": requires_approval,
                "execution_status": exec_status,
                "client_request_id": idempotency_key,
                "document_ids": attached_doc_ids,
            },
        )

        proposed_dto: AIProposedActionResponse | None = None
        spec = final_state.get("proposed_action_spec")
        if requires_approval and isinstance(spec, dict):
            action_type: ActionTypeLiteral = spec["action_type"]
            action_row = await self._approval_service.create_proposal(
                user_id=user_id,
                conversation_id=conv.id,
                message_id=assistant_msg.id,
                action_type=action_type,
                title=str(spec["title"]),
                description=str(spec["description"]),
                payload_json=dict(spec["payload_json"]),
            )
            proposed_dto = AIProposedActionResponse.model_validate(action_row)

        total_latency = int((time.perf_counter() - started) * 1000)
        await self._repo.add_usage_log(
            AIUsageLog(
                user_id=user_id,
                conversation_id=conv.id,
                provider=str(usage.get("provider", self._llm.provider_name)),
                model=str(usage.get("model", self._llm.model_name)),
                agent_name=selected_agent,
                intent=detected_intent,
                tools_called=list(final_state.get("tools_called", [])),
                prompt_tokens=int(usage.get("prompt_tokens", 0)),
                completion_tokens=int(usage.get("completion_tokens", 0)),
                total_tokens=int(usage.get("total_tokens", 0)),
                latency_ms=int(usage.get("latency_ms", total_latency) or total_latency),
                execution_status=exec_status,
            )
        )
        await self._repo.update_conversation_activity(conv=conv, timestamp=datetime.now(UTC))
        await self._session.commit()
        await self._session.refresh(assistant_msg)

        logger.info(
            "ai_chat_completed",
            extra={
                "agent": selected_agent,
                "intent": detected_intent,
                "tools_count": len(final_state.get("tools_called", [])),
                "latency_ms": total_latency,
                "execution_status": exec_status,
            },
        )

        return AIChatResponse(
            conversation_id=conv.id,
            message_id=assistant_msg.id,
            response=assistant_msg.content,
            intent=detected_intent,
            agent=selected_agent,
            confidence=confidence,
            data=structured_data,
            citations=citations,
            suggestions=suggestions,
            requires_approval=requires_approval,
            proposed_action=proposed_dto,
            execution_status=exec_status,
            created_at=assistant_msg.created_at,
        )

    async def stream_chat(
        self,
        *,
        user_id: UUID,
        payload: AIChatRequest,
        idempotency_key: str | None = None,
        is_disconnected: Any | None = None,
    ) -> AsyncIterator[str]:
        """Yield structured Server-Sent Events suitable for Flutter incremental rendering."""
        try:
            yield _format_sse(
                "metadata",
                {
                    "status": "started",
                    "conversation_id": str(payload.conversation_id)
                    if payload.conversation_id
                    else None,
                },
            )
            result = await self.chat(
                user_id=user_id,
                payload=payload,
                idempotency_key=idempotency_key,
            )

            if is_disconnected is not None and await is_disconnected():
                return

            yield _format_sse(
                "agent_routed",
                {
                    "conversation_id": str(result.conversation_id),
                    "message_id": str(result.message_id),
                    "intent": result.intent,
                    "agent": result.agent,
                    "confidence": result.confidence,
                },
            )

            # Stream grounded response incrementally in clean word-group chunks
            words = result.response.split(" ")
            chunk_size = 6
            for i in range(0, len(words), chunk_size):
                if is_disconnected is not None and await is_disconnected():
                    return
                piece = " ".join(words[i : i + chunk_size])
                if i + chunk_size < len(words):
                    piece += " "
                yield _format_sse("delta", {"content": piece})

            yield _format_sse("done", result.model_dump(mode="json"))
        except Exception as exc:
            logger.warning("ai_stream_failed", extra={"error_type": type(exc).__name__})
            yield _format_sse(
                "error",
                {
                    "code": getattr(exc, "error_code", "ai_stream_error"),
                    "message": "Unable to complete AI response safely.",
                },
            )

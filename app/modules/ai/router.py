"""AI assistant, conversation management, SSE streaming, and approval REST endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.ai import LLMProvider, get_llm_provider
from app.core.constants import DEFAULT_PAGE_SIZE, IDEMPOTENCY_KEY_HEADER, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import (
    AuthContext,
    get_app_settings,
    get_current_auth_context,
    get_db,
    rate_limit,
)
from app.modules.ai.approval_service import AIApprovalService
from app.modules.ai.conversation_service import AIConversationService
from app.modules.ai.schemas import (
    ActionDecisionRequest,
    AIChatRequest,
    AIChatResponse,
    AIMessageResponse,
    AIProposedActionResponse,
    ConversationCreateRequest,
    ConversationResponse,
    ConversationStatusLiteral,
    ConversationUpdateRequest,
)
from app.modules.ai.service import AIApplicationService
from app.modules.authentication.schemas import MessageResponse

router = APIRouter(prefix="/ai", tags=["AI Intelligence"])


def get_ai_llm_provider(settings: Settings = Depends(get_app_settings)) -> LLMProvider:
    """FastAPI dependency returning active LLMProvider (overridable in tests)."""
    return get_llm_provider(settings)


def _get_ai_app_service(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    llm: LLMProvider = Depends(get_ai_llm_provider),
) -> AIApplicationService:
    return AIApplicationService(session=db, settings=settings, llm_provider=llm)


def _get_conv_service(db: AsyncSession = Depends(get_db)) -> AIConversationService:
    return AIConversationService(session=db)


def _get_approval_service(db: AsyncSession = Depends(get_db)) -> AIApprovalService:
    return AIApprovalService(session=db)


@router.post(
    "/chat",
    response_model=APIResponse[AIChatResponse],
    dependencies=[Depends(rate_limit(scope="ai_chat", limit=30, window_seconds=60))],
    summary="Send message to FinPilot LangGraph multi-agent assistant",
)
async def ai_chat(
    payload: AIChatRequest,
    idempotency_key: str | None = Header(default=None, alias=IDEMPOTENCY_KEY_HEADER),
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIApplicationService = Depends(_get_ai_app_service),
) -> APIResponse[AIChatResponse]:
    res = await service.chat(
        user_id=auth.user.id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return APIResponse(data=res)


@router.post(
    "/chat/stream",
    dependencies=[Depends(rate_limit(scope="ai_chat", limit=30, window_seconds=60))],
    summary="Stream incremental SSE response from FinPilot AI assistant",
)
async def ai_chat_stream(
    payload: AIChatRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias=IDEMPOTENCY_KEY_HEADER),
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIApplicationService = Depends(_get_ai_app_service),
) -> StreamingResponse:
    return StreamingResponse(
        service.stream_chat(
            user_id=auth.user.id,
            payload=payload,
            idempotency_key=idempotency_key,
            is_disconnected=request.is_disconnected,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/conversations",
    response_model=PaginatedResponse[ConversationResponse],
    summary="List authenticated user's AI conversations",
)
async def list_conversations(
    conv_status: ConversationStatusLiteral | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIConversationService = Depends(_get_conv_service),
) -> PaginatedResponse[ConversationResponse]:
    items, total = await service.list_conversations(
        user_id=auth.user.id,
        status=conv_status,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=items,
        meta=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1,
        ),
    )


@router.post(
    "/conversations",
    response_model=APIResponse[ConversationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a new AI conversation thread",
)
async def create_conversation(
    payload: ConversationCreateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIConversationService = Depends(_get_conv_service),
) -> APIResponse[ConversationResponse]:
    created = await service.create_conversation(user_id=auth.user.id, payload=payload)
    return APIResponse(data=created, message="Conversation created")


@router.get(
    "/conversations/{conversation_id}",
    response_model=APIResponse[ConversationResponse],
    summary="Get AI conversation metadata",
)
async def get_conversation(
    conversation_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIConversationService = Depends(_get_conv_service),
) -> APIResponse[ConversationResponse]:
    conv = await service.get_conversation(user_id=auth.user.id, conversation_id=conversation_id)
    return APIResponse(data=conv)


@router.patch(
    "/conversations/{conversation_id}",
    response_model=APIResponse[ConversationResponse],
    summary="Rename or archive an AI conversation",
)
async def update_conversation(
    conversation_id: UUID,
    payload: ConversationUpdateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIConversationService = Depends(_get_conv_service),
) -> APIResponse[ConversationResponse]:
    updated = await service.update_conversation(
        user_id=auth.user.id,
        conversation_id=conversation_id,
        payload=payload,
    )
    return APIResponse(data=updated, message="Conversation updated")


@router.delete(
    "/conversations/{conversation_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete an AI conversation and its messages",
)
async def delete_conversation(
    conversation_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIConversationService = Depends(_get_conv_service),
) -> APIResponse[MessageResponse]:
    await service.delete_conversation(user_id=auth.user.id, conversation_id=conversation_id)
    return APIResponse(data=MessageResponse(message="Conversation deleted"))


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=PaginatedResponse[AIMessageResponse],
    summary="Get paginated message history for a conversation",
)
async def list_conversation_messages(
    conversation_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIConversationService = Depends(_get_conv_service),
) -> PaginatedResponse[AIMessageResponse]:
    items, total = await service.list_messages(
        user_id=auth.user.id,
        conversation_id=conversation_id,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=items,
        meta=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1,
        ),
    )


@router.post(
    "/actions/{action_id}/approve",
    response_model=APIResponse[AIProposedActionResponse],
    summary="Explicitly approve and execute a pending AI-proposed financial action",
)
async def approve_ai_action(
    action_id: UUID,
    payload: ActionDecisionRequest | None = None,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIApprovalService = Depends(_get_approval_service),
) -> APIResponse[AIProposedActionResponse]:
    res = await service.approve_action(
        user_id=auth.user.id,
        action_id=action_id,
        reason=payload.reason if payload else None,
    )
    return APIResponse(data=res, message="Action approved and executed")


@router.post(
    "/actions/{action_id}/reject",
    response_model=APIResponse[AIProposedActionResponse],
    summary="Reject a pending AI-proposed financial action",
)
async def reject_ai_action(
    action_id: UUID,
    payload: ActionDecisionRequest | None = None,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AIApprovalService = Depends(_get_approval_service),
) -> APIResponse[AIProposedActionResponse]:
    res = await service.reject_action(
        user_id=auth.user.id,
        action_id=action_id,
        reason=payload.reason if payload else None,
    )
    return APIResponse(data=res, message="Action rejected")

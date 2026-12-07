"""Application service for user-scoped AI conversation and message lifecycle."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.exceptions import ConversationNotFoundError
from app.modules.ai.models import AIConversation, AIMessage
from app.modules.ai.repository import AIRepository
from app.modules.ai.schemas import (
    AIMessageResponse,
    ConversationCreateRequest,
    ConversationResponse,
    ConversationUpdateRequest,
)


class AIConversationService:
    """Manages persistent AI conversations and bounded history retrieval."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = AIRepository(session)

    async def create_conversation(
        self,
        *,
        user_id: UUID,
        payload: ConversationCreateRequest,
    ) -> ConversationResponse:
        conv = AIConversation(user_id=user_id, title=payload.title, status="active")
        await self._repo.create_conversation(conv)
        await self._session.commit()
        await self._session.refresh(conv)
        return ConversationResponse.model_validate(conv)

    async def get_or_create_conversation(
        self,
        *,
        user_id: UUID,
        conversation_id: UUID | None,
        initial_message: str,
    ) -> AIConversation:
        if conversation_id is not None:
            conv = await self._repo.get_conversation_for_user(
                conversation_id=conversation_id, user_id=user_id
            )
            if conv is None:
                raise ConversationNotFoundError(message="AI conversation not found.")
            return conv

        preview = initial_message.strip().splitlines()[0][:60] or "Financial Assistant Chat"
        conv = AIConversation(
            user_id=user_id,
            title=preview,
            status="active",
            last_message_at=datetime.now(UTC),
        )
        await self._repo.create_conversation(conv)
        await self._session.flush()
        return conv

    async def list_conversations(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ConversationResponse], int]:
        rows, total = await self._repo.list_conversations_for_user(
            user_id=user_id, status=status, page=page, page_size=page_size
        )
        return [ConversationResponse.model_validate(r) for r in rows], total

    async def get_conversation(
        self, *, user_id: UUID, conversation_id: UUID
    ) -> ConversationResponse:
        conv = await self._repo.get_conversation_for_user(
            conversation_id=conversation_id, user_id=user_id
        )
        if conv is None:
            raise ConversationNotFoundError(message="AI conversation not found.")
        return ConversationResponse.model_validate(conv)

    async def update_conversation(
        self,
        *,
        user_id: UUID,
        conversation_id: UUID,
        payload: ConversationUpdateRequest,
    ) -> ConversationResponse:
        conv = await self._repo.get_conversation_for_user(
            conversation_id=conversation_id, user_id=user_id
        )
        if conv is None:
            raise ConversationNotFoundError(message="AI conversation not found.")
        if payload.title is not None:
            conv.title = payload.title
        if payload.status is not None:
            conv.status = payload.status
        await self._session.commit()
        await self._session.refresh(conv)
        return ConversationResponse.model_validate(conv)

    async def delete_conversation(self, *, user_id: UUID, conversation_id: UUID) -> None:
        conv = await self._repo.get_conversation_for_user(
            conversation_id=conversation_id, user_id=user_id
        )
        if conv is None:
            raise ConversationNotFoundError(message="AI conversation not found.")
        await self._session.delete(conv)
        await self._session.commit()

    async def list_messages(
        self,
        *,
        user_id: UUID,
        conversation_id: UUID,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[AIMessageResponse], int]:
        conv = await self._repo.get_conversation_for_user(
            conversation_id=conversation_id, user_id=user_id
        )
        if conv is None:
            raise ConversationNotFoundError(message="AI conversation not found.")
        rows, total = await self._repo.list_messages_for_user(
            conversation_id=conversation_id, user_id=user_id, page=page, page_size=page_size
        )
        return [self._to_msg_dto(m) for m in rows], total

    @staticmethod
    def _to_msg_dto(msg: AIMessage) -> AIMessageResponse:
        return AIMessageResponse(
            id=msg.id,
            conversation_id=msg.conversation_id,
            user_id=msg.user_id,
            role=msg.role,
            content=msg.content,
            intent=msg.intent,
            agent_name=msg.agent_name,
            confidence=float(msg.confidence) if msg.confidence is not None else None,
            metadata_json=msg.metadata_json,
            created_at=msg.created_at,
        )

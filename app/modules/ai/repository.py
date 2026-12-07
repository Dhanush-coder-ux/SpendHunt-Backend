"""Tenant-isolated SQLAlchemy repository for AI conversations, messages, and actions."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.models import AIConversation, AIMessage, AIProposedAction, AIUsageLog


class AIRepository:
    """Data-access layer strictly filtered by authenticated user_id."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_conversation(self, conv: AIConversation) -> AIConversation:
        self._session.add(conv)
        await self._session.flush()
        return conv

    async def get_conversation_for_user(
        self,
        *,
        conversation_id: UUID,
        user_id: UUID,
    ) -> AIConversation | None:
        stmt = select(AIConversation).where(
            AIConversation.id == conversation_id,
            AIConversation.user_id == user_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_conversations_for_user(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[AIConversation], int]:
        filters = [AIConversation.user_id == user_id]
        if status is not None:
            filters.append(AIConversation.status == status)
        total_stmt = select(func.count(AIConversation.id)).where(*filters)
        total = int((await self._session.execute(total_stmt)).scalar_one() or 0)

        stmt = (
            select(AIConversation)
            .where(*filters)
            .order_by(AIConversation.updated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.execute(stmt)).scalars().all())
        return items, total

    async def add_message(
        self,
        *,
        conversation_id: UUID,
        user_id: UUID,
        role: str,
        content: str,
        intent: str | None = None,
        agent_name: str | None = None,
        confidence: float | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> AIMessage:
        msg = AIMessage(
            conversation_id=conversation_id,
            user_id=user_id,
            role=role,
            content=content,
            intent=intent,
            agent_name=agent_name,
            confidence=Decimal(str(round(confidence, 4))) if confidence is not None else None,
            metadata_json=metadata_json or {},
        )
        self._session.add(msg)
        await self._session.flush()
        return msg

    async def list_messages_for_user(
        self,
        *,
        conversation_id: UUID,
        user_id: UUID,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[AIMessage], int]:
        filters = [
            AIMessage.conversation_id == conversation_id,
            AIMessage.user_id == user_id,
        ]
        total_stmt = select(func.count(AIMessage.id)).where(*filters)
        total = int((await self._session.execute(total_stmt)).scalar_one() or 0)
        stmt = (
            select(AIMessage)
            .where(*filters)
            .order_by(AIMessage.created_at.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.execute(stmt)).scalars().all())
        return items, total

    async def get_recent_messages(
        self,
        *,
        conversation_id: UUID,
        user_id: UUID,
        limit: int = 12,
    ) -> list[AIMessage]:
        """Return bounded recent message history in chronological order."""
        stmt = (
            select(AIMessage)
            .where(
                AIMessage.conversation_id == conversation_id,
                AIMessage.user_id == user_id,
            )
            .order_by(AIMessage.created_at.desc())
            .limit(limit)
        )
        rows = list((await self._session.execute(stmt)).scalars().all())
        rows.reverse()
        return rows

    async def get_latest_message_by_client_key(
        self,
        *,
        conversation_id: UUID | None,
        user_id: UUID,
        client_request_id: str,
    ) -> AIMessage | None:
        filters = [
            AIMessage.user_id == user_id,
            AIMessage.role == "assistant",
        ]
        if conversation_id is not None:
            filters.append(AIMessage.conversation_id == conversation_id)
        stmt = select(AIMessage).where(*filters).order_by(AIMessage.created_at.desc()).limit(20)
        for msg in (await self._session.execute(stmt)).scalars().all():
            if msg.metadata_json.get("client_request_id") == client_request_id:
                return msg
        return None

    async def create_proposed_action(self, action: AIProposedAction) -> AIProposedAction:
        self._session.add(action)
        await self._session.flush()
        return action

    async def get_action_for_user(
        self,
        *,
        action_id: UUID,
        user_id: UUID,
        with_for_update: bool = False,
    ) -> AIProposedAction | None:
        stmt = select(AIProposedAction).where(
            AIProposedAction.id == action_id,
            AIProposedAction.user_id == user_id,
        )
        if with_for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def add_usage_log(self, log: AIUsageLog) -> AIUsageLog:
        self._session.add(log)
        await self._session.flush()
        return log

    async def update_conversation_activity(
        self,
        *,
        conv: AIConversation,
        timestamp: datetime,
    ) -> None:
        conv.last_message_at = timestamp
        await self._session.flush()

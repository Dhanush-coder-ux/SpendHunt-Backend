"""Celery background tasks for AI summaries, conversation titles, and report narratives."""

import asyncio
from collections.abc import Coroutine
from typing import TypeVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ai import get_llm_provider
from app.core.ai.schemas import LLMMessage
from app.core.logging import get_logger
from app.database.session import db_manager
from app.modules.ai.repository import AIRepository
from app.modules.insights.service import FinancialInsightsService
from app.workers.celery_app import celery_app

logger = get_logger(__name__)

_T = TypeVar("_T")


def _run[T](coro: Coroutine[object, object, T]) -> T:
    return asyncio.run(coro)


async def generate_conversation_title_for_user(
    session: AsyncSession,
    *,
    conversation_id: UUID,
    user_id: UUID,
) -> str | None:
    """Idempotently generate a concise conversation title from the first user message."""
    repo = AIRepository(session)
    conv = await repo.get_conversation_for_user(conversation_id=conversation_id, user_id=user_id)
    if conv is None:
        return None
    msgs = await repo.get_recent_messages(conversation_id=conv.id, user_id=user_id, limit=2)
    first_user = next((m for m in msgs if m.role == "user"), None)
    if first_user is None:
        return conv.title

    llm = get_llm_provider()
    if llm.is_configured:
        try:
            res = await llm.generate(
                messages=[
                    LLMMessage(
                        role="system",
                        content="Summarize the finance question into a 3-6 word plain title.",
                    ),
                    LLMMessage(role="user", content=first_user.content[:200]),
                ],
                temperature=0.1,
            )
            title = res.text.strip().strip('"')[:120]
            if title:
                conv.title = title
                await session.commit()
                return conv.title
        except Exception as exc:
            logger.debug("ai_title_llm_fallback", extra={"error_type": type(exc).__name__})

    conv.title = first_user.content.strip().splitlines()[0][:60] or conv.title
    await session.commit()
    return conv.title


async def generate_user_insights_background(session: AsyncSession, *, user_id: UUID) -> int:
    """Idempotently run deterministic financial insights refresh for one user."""
    svc = FinancialInsightsService(session)
    return await svc.generate_insights_for_user(user_id=user_id, currency="INR")


@celery_app.task(name="finpilot.ai_generate_conversation_title")  # type: ignore[untyped-decorator]
def ai_generate_conversation_title_task(conversation_id: str, user_id: str) -> str | None:
    """Celery task summarizing an AI conversation into a short title."""

    async def _op() -> str | None:
        async with db_manager.session_factory() as session:
            return await generate_conversation_title_for_user(
                session,
                conversation_id=UUID(conversation_id),
                user_id=UUID(user_id),
            )

    return _run(_op())


@celery_app.task(name="finpilot.ai_refresh_user_insights")  # type: ignore[untyped-decorator]
def ai_refresh_user_insights_task(user_id: str) -> int:
    """Celery task refreshing rule-based insights for a specific user."""

    async def _op() -> int:
        async with db_manager.session_factory() as session:
            return await generate_user_insights_background(session, user_id=UUID(user_id))

    return _run(_op())

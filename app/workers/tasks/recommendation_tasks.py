"""Celery tasks for M8 scheduled recommendations, expiration, reviews, and action plans."""

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.database.session import db_manager
from app.modules.notifications.repository import NotificationRepository
from app.modules.recommendations.engine import RecommendationEngine
from app.modules.recommendations.intelligence_engine import DeterministicIntelligenceEngine
from app.modules.recommendations.repository import RecommendationRepository
from app.modules.users.models import User
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


def _run_async[T](coro: Coroutine[object, object, T]) -> T:
    return asyncio.run(coro)


async def run_recommendation_cycle_for_user(
    session: AsyncSession, *, user_id: UUID, currency: str = "INR"
) -> int:
    """Idempotently expire stale items and generate non-duplicate M8 recommendations."""
    engine = RecommendationEngine(session)
    rows, _bundle = await engine.generate_for_user(user_id=user_id, currency=currency)
    await session.commit()
    return len(rows)


async def run_recommendation_expiration_sweep(session: AsyncSession) -> int:
    """Expire past-due recommendations across all users cleanly."""
    repo = RecommendationRepository(session)
    expired = await repo.expire_stale_recommendations()
    await session.commit()
    return expired


async def run_weekly_spending_review_for_user(
    session: AsyncSession, *, user_id: UUID, currency: str = "INR"
) -> bool:
    """Run deterministic weekly spending review notification without unnecessary LLM calls."""
    bundle = await DeterministicIntelligenceEngine(session).build_bundle(
        user_id=user_id, currency=currency
    )
    if bundle.spending.monthly_total_spend <= 0:
        return False
    week_key = datetime.now(UTC).strftime("%Y-W%W")
    await NotificationRepository(session).create_idempotent(
        user_id=user_id,
        title="Weekly Financial Intelligence Digest",
        message=(
            f"Monthly spend: {currency} {bundle.spending.monthly_total_spend} "
            f"(avg {currency} {bundle.spending.daily_average_spend}/day). "
            f"Emergency reserve coverage: {bundle.emergency_fund.coverage_percentage}%."
        ),
        category="recommendations",
        event_type="recommendation_generated",
        dedupe_key=f"weekly_digest:{week_key}:{currency}",
        action_route="/recommendations",
    )
    await session.commit()
    return True


async def _active_user_ids(session: AsyncSession) -> list[UUID]:
    stmt = select(User.id).where(User.is_active.is_(True))
    return list((await session.execute(stmt)).scalars().all())


@celery_app.task(  # type: ignore[untyped-decorator]
    name="finpilot.generate_scheduled_recommendations",
    bind=True,
    max_retries=2,
)
def generate_scheduled_recommendations_task(self: object) -> dict[str, int]:
    """Generate personalized recommendations for all active users respecting cooldowns."""

    async def _op() -> dict[str, int]:
        total_created = 0
        async with db_manager.session_factory() as session:
            uids = await _active_user_ids(session)
            for uid in uids:
                total_created += await run_recommendation_cycle_for_user(session, user_id=uid)
            return {"users_processed": len(uids), "recommendations_created": total_created}

    try:
        return _run_async(_op())
    except Exception as exc:
        logger.warning("m8_rec_schedule_error", extra={"error": type(exc).__name__})
        retry_fn = getattr(self, "retry", None)
        if callable(retry_fn):
            raise retry_fn(exc=exc, countdown=30) from exc
        raise


@celery_app.task(name="finpilot.expire_stale_recommendations")  # type: ignore[untyped-decorator]
def expire_stale_recommendations_task() -> int:
    """Sweep and expire outdated recommendations."""

    async def _op() -> int:
        async with db_manager.session_factory() as session:
            return await run_recommendation_expiration_sweep(session)

    return _run_async(_op())


@celery_app.task(name="finpilot.weekly_spending_review")  # type: ignore[untyped-decorator]
def weekly_spending_review_task() -> int:
    """Emit deterministic weekly spending & emergency-reserve digests."""

    async def _op() -> int:
        sent = 0
        async with db_manager.session_factory() as session:
            for uid in await _active_user_ids(session):
                if await run_weekly_spending_review_for_user(session, user_id=uid):
                    sent += 1
        return sent

    return _run_async(_op())

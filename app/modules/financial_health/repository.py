"""Repository for persisting and querying FinancialHealthSnapshot records."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.financial_health.models import FinancialHealthSnapshot


class FinancialHealthRepository:
    """User-scoped persistence repository for monthly health snapshots."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert_monthly_snapshot(
        self,
        *,
        user_id: UUID,
        currency: str,
        snapshot_month: str,
        overall_score: int | None,
        status: str,
        tier: str,
        components_json: dict[str, Any],
        metrics_json: dict[str, Any],
        computed_at: datetime,
    ) -> FinancialHealthSnapshot:
        stmt = select(FinancialHealthSnapshot).where(
            FinancialHealthSnapshot.user_id == user_id,
            FinancialHealthSnapshot.currency == currency,
            FinancialHealthSnapshot.snapshot_month == snapshot_month,
        )
        existing = (await self._session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            existing.overall_score = overall_score
            existing.status = status
            existing.tier = tier
            existing.components_json = components_json
            existing.metrics_json = metrics_json
            existing.computed_at = computed_at
            await self._session.flush()
            return existing

        snap = FinancialHealthSnapshot(
            user_id=user_id,
            currency=currency,
            snapshot_month=snapshot_month,
            overall_score=overall_score,
            status=status,
            tier=tier,
            components_json=components_json,
            metrics_json=metrics_json,
            computed_at=computed_at,
        )
        self._session.add(snap)
        await self._session.flush()
        return snap

    async def list_history(
        self,
        *,
        user_id: UUID,
        currency: str,
        limit: int = 12,
    ) -> list[FinancialHealthSnapshot]:
        stmt = (
            select(FinancialHealthSnapshot)
            .where(
                FinancialHealthSnapshot.user_id == user_id,
                FinancialHealthSnapshot.currency == currency,
            )
            .order_by(FinancialHealthSnapshot.snapshot_month.desc())
            .limit(limit)
        )
        rows = list((await self._session.execute(stmt)).scalars().all())
        rows.reverse()
        return rows

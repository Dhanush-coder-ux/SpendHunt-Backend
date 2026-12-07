"""Repository for persistent deduplicated FinancialInsight records."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.insights.models import FinancialInsight


class InsightRepository:
    """User-scoped persistence repository with dedupe_key uniqueness."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_idempotent(
        self,
        *,
        user_id: UUID,
        insight_type: str,
        severity: str,
        title: str,
        description: str,
        supporting_metrics: dict[str, Any],
        period_label: str,
        period_start: datetime,
        period_end: datetime,
        dedupe_key: str,
    ) -> tuple[FinancialInsight, bool]:
        """Insert a FinancialInsight unless `(user_id, dedupe_key)` already exists."""
        existing_stmt = select(FinancialInsight).where(
            FinancialInsight.user_id == user_id,
            FinancialInsight.dedupe_key == dedupe_key,
        )
        existing = (await self._session.execute(existing_stmt)).scalar_one_or_none()
        if existing is not None:
            return existing, False

        insight = FinancialInsight(
            user_id=user_id,
            insight_type=insight_type,
            severity=severity,
            title=title,
            description=description,
            supporting_metrics=supporting_metrics,
            period_label=period_label,
            period_start=period_start,
            period_end=period_end,
            dedupe_key=dedupe_key,
            status="unread",
        )
        try:
            async with self._session.begin_nested():
                self._session.add(insight)
                await self._session.flush()
            return insight, True
        except IntegrityError:
            after_race = (await self._session.execute(existing_stmt)).scalar_one()
            return after_race, False

    async def get_by_id_for_user(
        self, *, insight_id: UUID, user_id: UUID
    ) -> FinancialInsight | None:
        stmt = select(FinancialInsight).where(
            FinancialInsight.id == insight_id,
            FinancialInsight.user_id == user_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        insight_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FinancialInsight], int]:
        filters = [FinancialInsight.user_id == user_id]
        if status is not None:
            filters.append(FinancialInsight.status == status)
        if insight_type is not None:
            filters.append(FinancialInsight.insight_type == insight_type)

        total_stmt = select(func.count(FinancialInsight.id)).where(*filters)
        total = int((await self._session.execute(total_stmt)).scalar_one() or 0)

        stmt = (
            select(FinancialInsight)
            .where(*filters)
            .order_by(FinancialInsight.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.execute(stmt)).scalars().all())
        return items, total

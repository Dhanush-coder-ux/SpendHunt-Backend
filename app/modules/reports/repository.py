"""SQLAlchemy repository for FinancialReport records."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.models import FinancialReport


class FinancialReportRepository:
    """User-scoped persistence repository for generated financial reports."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, report: FinancialReport) -> FinancialReport:
        self._session.add(report)
        await self._session.flush()
        return report

    async def get_by_id_for_user(self, *, report_id: UUID, user_id: UUID) -> FinancialReport | None:
        stmt = select(FinancialReport).where(
            FinancialReport.id == report_id,
            FinancialReport.user_id == user_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_by_id(self, report_id: UUID) -> FinancialReport | None:
        stmt = select(FinancialReport).where(FinancialReport.id == report_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FinancialReport], int]:
        total_stmt = select(func.count(FinancialReport.id)).where(
            FinancialReport.user_id == user_id
        )
        total = int((await self._session.execute(total_stmt)).scalar_one() or 0)

        stmt = (
            select(FinancialReport)
            .where(FinancialReport.user_id == user_id)
            .order_by(FinancialReport.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.execute(stmt)).scalars().all())
        return items, total

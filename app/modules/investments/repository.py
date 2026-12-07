"""SQLAlchemy repository for Investment, InvestmentTransaction, and InvestmentValuation."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.investments.models import (
    Investment,
    InvestmentTransaction,
    InvestmentValuation,
)


class InvestmentRepository:
    """Data-access layer scoped strictly by user_id."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, investment: Investment) -> Investment:
        self.session.add(investment)
        await self.session.flush()
        return investment

    async def get_by_id_for_user(
        self,
        *,
        investment_id: UUID,
        user_id: UUID,
        with_for_update: bool = False,
    ) -> Investment | None:
        stmt = select(Investment).where(
            Investment.id == investment_id,
            Investment.user_id == user_id,
        )
        if with_for_update:
            stmt = stmt.with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_detail_for_user(
        self,
        *,
        investment_id: UUID,
        user_id: UUID,
    ) -> Investment | None:
        stmt = (
            select(Investment)
            .where(
                Investment.id == investment_id,
                Investment.user_id == user_id,
            )
            .options(
                selectinload(Investment.transactions),
                selectinload(Investment.valuations),
            )
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        asset_type: str | None = None,
        status: str | None = None,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Investment], int]:
        filters = [Investment.user_id == user_id]
        if asset_type is not None:
            filters.append(Investment.asset_type == asset_type)
        if status is not None:
            filters.append(Investment.status == status)
        if currency is not None:
            filters.append(Investment.currency == currency)

        total_stmt = select(func.count(Investment.id)).where(*filters)
        total = int((await self.session.execute(total_stmt)).scalar_one() or 0)

        stmt = (
            select(Investment)
            .where(*filters)
            .order_by(Investment.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def list_active_for_user(
        self,
        *,
        user_id: UUID,
        currency: str | None = None,
    ) -> list[Investment]:
        filters = [
            Investment.user_id == user_id,
            Investment.status == "active",
        ]
        if currency is not None:
            filters.append(Investment.currency == currency)
        stmt = select(Investment).where(*filters).order_by(Investment.created_at.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def add_transaction(self, tx: InvestmentTransaction) -> InvestmentTransaction:
        self.session.add(tx)
        await self.session.flush()
        return tx

    async def list_transactions(
        self,
        *,
        investment_id: UUID,
        user_id: UUID,
        limit: int = 50,
    ) -> list[InvestmentTransaction]:
        stmt = (
            select(InvestmentTransaction)
            .where(
                InvestmentTransaction.investment_id == investment_id,
                InvestmentTransaction.user_id == user_id,
            )
            .order_by(
                InvestmentTransaction.transaction_date.desc(),
                InvestmentTransaction.created_at.desc(),
            )
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def add_valuation(self, valuation: InvestmentValuation) -> InvestmentValuation:
        self.session.add(valuation)
        await self.session.flush()
        return valuation

    async def list_valuations(
        self,
        *,
        investment_id: UUID,
        limit: int = 100,
    ) -> list[InvestmentValuation]:
        stmt = (
            select(InvestmentValuation)
            .where(InvestmentValuation.investment_id == investment_id)
            .order_by(
                InvestmentValuation.valuation_date.desc(),
                InvestmentValuation.created_at.desc(),
            )
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_valuations_for_user(
        self,
        *,
        user_id: UUID,
        currency: str,
    ) -> list[tuple[InvestmentValuation, Investment]]:
        stmt = (
            select(InvestmentValuation, Investment)
            .join(Investment, Investment.id == InvestmentValuation.investment_id)
            .where(
                Investment.user_id == user_id,
                Investment.currency == currency,
                Investment.status == "active",
            )
            .order_by(InvestmentValuation.valuation_date.asc())
        )
        rows = (await self.session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows]

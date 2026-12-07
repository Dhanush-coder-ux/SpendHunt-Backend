"""Tenant-isolated repository for budgets and SQL expense aggregations."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.budgets.models import Budget, BudgetCategory
from app.modules.categories.models import TransactionCategory
from app.modules.transactions.models import Transaction


class BudgetRepository:
    """Data access layer for Budget, BudgetCategory, and eligible transaction queries."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, budget: Budget) -> Budget:
        """Persist a new Budget and its initial allocations."""
        self._session.add(budget)
        await self._session.flush()
        return budget

    async def get_by_id_for_user(self, *, budget_id: UUID, user_id: UUID) -> Budget | None:
        """Fetch Budget with allocations strictly owned by user_id."""
        stmt = (
            select(Budget)
            .where(Budget.id == budget_id, Budget.user_id == user_id)
            .options(selectinload(Budget.category_allocations))
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_paginated(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        currency: str | None = None,
        active_on: datetime | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Budget], int]:
        """List user-owned budgets with filters and pagination."""
        base_stmt = select(Budget).where(Budget.user_id == user_id)
        if status is not None:
            base_stmt = base_stmt.where(Budget.status == status)
        if currency is not None:
            base_stmt = base_stmt.where(Budget.currency == currency)
        if active_on is not None:
            base_stmt = base_stmt.where(
                Budget.start_date <= active_on,
                Budget.end_date >= active_on,
            )

        total_items = int(
            (
                await self._session.execute(select(func.count()).select_from(base_stmt.subquery()))
            ).scalar_one()
        )
        stmt = (
            base_stmt.options(selectinload(Budget.category_allocations))
            .order_by(Budget.start_date.desc(), Budget.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.execute(stmt)).scalars().all())
        return items, total_items

    async def list_active_by_currency(self, *, user_id: UUID, currency: str) -> list[Budget]:
        """Return all active budgets for a user and currency."""
        stmt = (
            select(Budget)
            .where(
                Budget.user_id == user_id,
                Budget.currency == currency,
                Budget.status == "active",
            )
            .options(selectinload(Budget.category_allocations))
            .order_by(Budget.start_date.desc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def delete(self, budget: Budget) -> None:
        """Delete a Budget and cascade its allocations."""
        await self._session.delete(budget)
        await self._session.flush()

    async def get_category_names(self, category_ids: list[UUID]) -> dict[UUID, str]:
        """Fetch display names for a list of category IDs."""
        if not category_ids:
            return {}
        stmt = select(TransactionCategory.id, TransactionCategory.name).where(
            TransactionCategory.id.in_(category_ids)
        )
        rows = (await self._session.execute(stmt)).all()
        return {row[0]: str(row[1]) for row in rows}

    @staticmethod
    def _budget_tx_predicate(budget: Budget) -> ColumnElement[bool]:
        """Build SQL predicate matching eligible posted expense transactions for a Budget."""
        clauses: list[ColumnElement[bool]] = [
            Transaction.transaction_date >= budget.start_date,
            Transaction.transaction_date <= budget.end_date,
        ]
        cat_ids = [alloc.category_id for alloc in budget.category_allocations]
        if cat_ids:
            clauses.append(Transaction.category_id.in_(cat_ids))
        return and_(*clauses)

    async def compute_spent_by_category(
        self,
        *,
        user_id: UUID,
        currency: str,
        start_date: datetime,
        end_date: datetime,
        category_ids: list[UUID] | None = None,
    ) -> tuple[Decimal, dict[UUID | None, Decimal]]:
        """Aggregate actual posted expense transactions over [start_date, end_date]."""
        conditions: list[ColumnElement[bool]] = [
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.transaction_type == "expense",
            Transaction.currency == currency,
            Transaction.transaction_date >= start_date,
            Transaction.transaction_date <= end_date,
        ]
        if category_ids:
            conditions.append(Transaction.category_id.in_(category_ids))

        stmt = (
            select(
                Transaction.category_id,
                func.coalesce(func.sum(Transaction.amount), Decimal("0.00")),
            )
            .where(*conditions)
            .group_by(Transaction.category_id)
        )
        rows = (await self._session.execute(stmt)).all()

        total = Decimal("0.00")
        by_cat: dict[UUID | None, Decimal] = {}
        for cat_id, raw_sum in rows:
            dec = Decimal(str(raw_sum)).quantize(Decimal("0.01"))
            by_cat[cat_id] = dec
            total += dec
        return total.quantize(Decimal("0.01")), by_cat

    async def compute_deduplicated_spent(
        self,
        *,
        user_id: UUID,
        currency: str,
        budgets: list[Budget],
    ) -> Decimal:
        """Compute exact expense sum across overlapping budgets without double-counting."""
        if not budgets:
            return Decimal("0.00")

        per_budget_predicates = [self._budget_tx_predicate(b) for b in budgets]
        stmt = select(func.coalesce(func.sum(Transaction.amount), Decimal("0.00"))).where(
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.transaction_type == "expense",
            Transaction.currency == currency,
            or_(*per_budget_predicates),
        )
        val = (await self._session.execute(stmt)).scalar_one()
        return Decimal(str(val)).quantize(Decimal("0.01"))

    async def list_budget_transactions(
        self,
        *,
        user_id: UUID,
        budget: Budget,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Transaction], int]:
        """List eligible posted expense transactions matching a budget's rules."""
        conditions: list[ColumnElement[bool]] = [
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.transaction_type == "expense",
            Transaction.currency == budget.currency,
            self._budget_tx_predicate(budget),
        ]
        base_stmt = select(Transaction).where(*conditions)
        total = int(
            (
                await self._session.execute(select(func.count()).select_from(base_stmt.subquery()))
            ).scalar_one()
        )
        stmt = (
            base_stmt.order_by(Transaction.transaction_date.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = list((await self._session.execute(stmt)).scalars().all())
        return rows, total

    async def get_allocation(
        self, *, budget_id: UUID, allocation_id: UUID
    ) -> BudgetCategory | None:
        """Fetch BudgetCategory allocation inside a specific budget."""
        stmt = select(BudgetCategory).where(
            BudgetCategory.id == allocation_id,
            BudgetCategory.budget_id == budget_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

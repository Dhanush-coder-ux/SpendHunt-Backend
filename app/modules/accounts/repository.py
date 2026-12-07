"""Tenant-isolated repository for FinancialAccount with row-level locking."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.models import FinancialAccount
from app.modules.transactions.models import Transaction, Transfer


class AccountRepository:
    """Data access layer for user-owned financial accounts."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, account: FinancialAccount) -> FinancialAccount:
        """Insert and flush a new FinancialAccount."""
        self._session.add(account)
        await self._session.flush()
        return account

    async def get_by_id_for_user(
        self, *, account_id: UUID, user_id: UUID
    ) -> FinancialAccount | None:
        """Fetch account strictly owned by user_id."""
        stmt = select(FinancialAccount).where(
            FinancialAccount.id == account_id,
            FinancialAccount.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_many_for_update(
        self, *, account_ids: list[UUID], user_id: UUID
    ) -> dict[UUID, FinancialAccount]:
        """Acquire row-level locks in deterministic sorted UUID order to prevent deadlocks."""
        ordered_ids = sorted(set(account_ids))
        stmt = (
            select(FinancialAccount)
            .where(
                FinancialAccount.id.in_(ordered_ids),
                FinancialAccount.user_id == user_id,
            )
            .order_by(FinancialAccount.id.asc())
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        accounts = result.scalars().all()
        return {acct.id: acct for acct in accounts}

    async def list_paginated(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        account_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FinancialAccount], int]:
        """List user-owned accounts with optional filters and total count."""
        base_stmt = select(FinancialAccount).where(FinancialAccount.user_id == user_id)
        if status is not None:
            base_stmt = base_stmt.where(FinancialAccount.status == status)
        if account_type is not None:
            base_stmt = base_stmt.where(FinancialAccount.account_type == account_type)

        count_stmt = select(func.count()).select_from(base_stmt.subquery())
        total_items = int((await self._session.execute(count_stmt)).scalar_one())

        items_stmt = (
            base_stmt.order_by(FinancialAccount.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.execute(items_stmt)).scalars().all())
        return items, total_items

    async def has_financial_history(self, *, account_id: UUID, user_id: UUID) -> bool:
        """Return True if any transaction or transfer references this account."""
        tx_stmt = (
            select(Transaction.id)
            .where(
                Transaction.user_id == user_id,
                or_(
                    Transaction.account_id == account_id,
                    Transaction.destination_account_id == account_id,
                ),
            )
            .limit(1)
        )
        if (await self._session.execute(tx_stmt)).scalar_one_or_none() is not None:
            return True

        tr_stmt = (
            select(Transfer.id)
            .where(
                Transfer.user_id == user_id,
                or_(
                    Transfer.source_account_id == account_id,
                    Transfer.destination_account_id == account_id,
                ),
            )
            .limit(1)
        )
        return (await self._session.execute(tr_stmt)).scalar_one_or_none() is not None

    async def delete(self, account: FinancialAccount) -> None:
        """Delete an unused FinancialAccount record."""
        await self._session.delete(account)
        await self._session.flush()

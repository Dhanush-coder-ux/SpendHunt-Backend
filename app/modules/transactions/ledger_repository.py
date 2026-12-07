"""Repository for double-entry ledger accounts, immutable journal entries, and balances."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.transactions.models import JournalEntry, JournalEntryLine, LedgerAccount


class LedgerRepository:
    """Data access layer for double-entry accounting entities."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_financial_account(
        self, *, user_id: UUID, financial_account_id: UUID
    ) -> LedgerAccount | None:
        """Fetch LedgerAccount bound to a user's FinancialAccount."""
        stmt = select(LedgerAccount).where(
            LedgerAccount.user_id == user_id,
            LedgerAccount.financial_account_id == financial_account_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_code(self, *, user_id: UUID, code: str, currency: str) -> LedgerAccount | None:
        """Fetch system/nominal LedgerAccount by (user_id, code, currency)."""
        stmt = select(LedgerAccount).where(
            LedgerAccount.user_id == user_id,
            LedgerAccount.code == code,
            LedgerAccount.currency == currency,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_ledger_account(self, account: LedgerAccount) -> LedgerAccount:
        """Create and flush a LedgerAccount."""
        self._session.add(account)
        await self._session.flush()
        return account

    async def create_journal_entry(self, entry: JournalEntry) -> JournalEntry:
        """Insert an immutable JournalEntry with its lines."""
        self._session.add(entry)
        await self._session.flush()
        return entry

    async def get_journal_entry(self, *, user_id: UUID, entry_id: UUID) -> JournalEntry | None:
        """Fetch a JournalEntry with lines strictly scoped to user_id."""
        stmt = (
            select(JournalEntry)
            .where(JournalEntry.id == entry_id, JournalEntry.user_id == user_id)
            .options(selectinload(JournalEntry.lines))
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def has_reversal_entry(self, *, user_id: UUID, original_entry_id: UUID) -> bool:
        """Return True if a reversal entry already exists for original_entry_id."""
        stmt = select(JournalEntry.id).where(
            JournalEntry.user_id == user_id,
            JournalEntry.reverses_entry_id == original_entry_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def compute_net_debit_minus_credit(
        self, *, user_id: UUID, ledger_account_id: UUID
    ) -> Decimal:
        """Aggregate SUM(debit_amount) - SUM(credit_amount) for posted ledger lines."""
        stmt = (
            select(
                func.coalesce(func.sum(JournalEntryLine.debit_amount), Decimal("0.00"))
                - func.coalesce(func.sum(JournalEntryLine.credit_amount), Decimal("0.00"))
            )
            .join(JournalEntry, JournalEntry.id == JournalEntryLine.journal_entry_id)
            .where(
                JournalEntry.user_id == user_id,
                JournalEntry.status == "posted",
                JournalEntryLine.ledger_account_id == ledger_account_id,
            )
        )
        result = await self._session.execute(stmt)
        val = result.scalar_one()
        return Decimal(str(val)).quantize(Decimal("0.01"))

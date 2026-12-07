"""Double-entry accounting service enforcing balanced immutable journal postings."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.core.exceptions import FinancialIntegrityError, NotFoundError
from app.modules.accounts.models import FinancialAccount
from app.modules.transactions.ledger_repository import LedgerRepository
from app.modules.transactions.models import JournalEntry, JournalEntryLine, LedgerAccount


def quantize_money(amount: Decimal) -> Decimal:
    """Round monetary amount using exact Decimal precision (2 decimal places)."""
    return amount.quantize(MONEY_QUANTIZE)


@dataclass(frozen=True, slots=True)
class JournalLineInput:
    """Immutable specification for a single debit or credit line."""

    ledger_account_id: UUID
    currency: str
    debit_amount: Decimal = Decimal("0.00")
    credit_amount: Decimal = Decimal("0.00")


class LedgerService:
    """Enforces double-entry invariants: SUM(debits) == SUM(credits) and immutable postings."""

    def __init__(self, session: AsyncSession) -> None:
        self._repo = LedgerRepository(session)

    async def ensure_financial_ledger_account(
        self, *, user_id: UUID, financial_account: FinancialAccount
    ) -> LedgerAccount:
        """Return existing LedgerAccount for FinancialAccount or create one."""
        existing = await self._repo.get_by_financial_account(
            user_id=user_id,
            financial_account_id=financial_account.id,
        )
        if existing is not None:
            return existing

        ledger_type = "liability" if financial_account.account_type == "credit_card" else "asset"
        record = LedgerAccount(
            user_id=user_id,
            financial_account_id=financial_account.id,
            code=f"ACCT_{financial_account.id}",
            name=financial_account.name,
            ledger_type=ledger_type,
            currency=financial_account.currency,
            is_system=False,
        )
        return await self._repo.create_ledger_account(record)

    async def ensure_nominal_ledger_account(
        self,
        *,
        user_id: UUID,
        code: str,
        name: str,
        ledger_type: str,
        currency: str,
    ) -> LedgerAccount:
        """Return or create a user-scoped nominal ledger account (equity/income/expense)."""
        existing = await self._repo.get_by_code(
            user_id=user_id,
            code=code,
            currency=currency,
        )
        if existing is not None:
            return existing

        record = LedgerAccount(
            user_id=user_id,
            financial_account_id=None,
            code=code,
            name=name,
            ledger_type=ledger_type,
            currency=currency,
            is_system=True,
        )
        return await self._repo.create_ledger_account(record)

    async def post_journal_entry(
        self,
        *,
        user_id: UUID,
        reference_type: str,
        reference_id: UUID,
        description: str,
        lines: list[JournalLineInput],
        posted_at: datetime | None = None,
        reverses_entry_id: UUID | None = None,
    ) -> JournalEntry:
        """Validate double-entry balance and post immutable JournalEntry."""
        if len(lines) < 2:
            raise FinancialIntegrityError(
                "A double-entry journal entry requires at least two lines."
            )

        currencies = {line.currency for line in lines}
        if len(currencies) != 1:
            raise FinancialIntegrityError(
                "All lines within a journal entry must share the same currency."
            )

        total_debits = Decimal("0.00")
        total_credits = Decimal("0.00")
        orm_lines: list[JournalEntryLine] = []

        for line in lines:
            debit = quantize_money(line.debit_amount)
            credit = quantize_money(line.credit_amount)
            if debit < Decimal("0.00") or credit < Decimal("0.00"):
                raise FinancialIntegrityError("Ledger line amounts cannot be negative.")
            if not (
                (debit > Decimal("0.00") and credit == Decimal("0.00"))
                or (credit > Decimal("0.00") and debit == Decimal("0.00"))
            ):
                raise FinancialIntegrityError(
                    "Each journal entry line must contain strictly either a debit or a credit."
                )

            total_debits += debit
            total_credits += credit
            orm_lines.append(
                JournalEntryLine(
                    ledger_account_id=line.ledger_account_id,
                    debit_amount=debit,
                    credit_amount=credit,
                    currency=line.currency,
                )
            )

        if total_debits <= Decimal("0.00") or total_debits != total_credits:
            raise FinancialIntegrityError(
                f"Unbalanced journal entry: debits ({total_debits}) != credits ({total_credits})."
            )

        entry = JournalEntry(
            user_id=user_id,
            reference_type=reference_type,
            reference_id=reference_id,
            reverses_entry_id=reverses_entry_id,
            description=description[:255],
            status="posted",
            posted_at=posted_at or datetime.now(UTC),
            lines=orm_lines,
        )
        return await self._repo.create_journal_entry(entry)

    async def create_reversal_entry(
        self,
        *,
        user_id: UUID,
        original_entry_id: UUID,
        description: str,
        posted_at: datetime | None = None,
    ) -> JournalEntry:
        """Post an exact opposite reversal JournalEntry without mutating posted history."""
        original = await self._repo.get_journal_entry(
            user_id=user_id,
            entry_id=original_entry_id,
        )
        if original is None:
            raise NotFoundError("Original journal entry not found.")

        if await self._repo.has_reversal_entry(
            user_id=user_id,
            original_entry_id=original_entry_id,
        ):
            raise FinancialIntegrityError("Journal entry has already been reversed.")

        reversed_lines = [
            JournalLineInput(
                ledger_account_id=line.ledger_account_id,
                currency=line.currency,
                debit_amount=line.credit_amount,
                credit_amount=line.debit_amount,
            )
            for line in original.lines
        ]
        return await self.post_journal_entry(
            user_id=user_id,
            reference_type="reversal",
            reference_id=original.reference_id,
            reverses_entry_id=original.id,
            description=description,
            lines=reversed_lines,
            posted_at=posted_at,
        )

    async def get_ledger_balance(self, *, user_id: UUID, financial_account_id: UUID) -> Decimal:
        """Compute signed ledger balance SUM(debit) - SUM(credit) for a FinancialAccount."""
        ledger_acct = await self._repo.get_by_financial_account(
            user_id=user_id,
            financial_account_id=financial_account_id,
        )
        if ledger_acct is None:
            return Decimal("0.00")
        return await self._repo.compute_net_debit_minus_credit(
            user_id=user_id,
            ledger_account_id=ledger_acct.id,
        )

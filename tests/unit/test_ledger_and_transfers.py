"""Unit and integration tests for Double-Entry Ledger invariants and reconciliation."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import FinancialIntegrityError
from app.modules.accounts.models import FinancialAccount
from app.modules.accounts.schemas import AccountCreate
from app.modules.accounts.service import AccountService, BalanceService
from app.modules.transactions.ledger_service import JournalLineInput, LedgerService
from app.modules.transactions.models import JournalEntry
from app.modules.users.repository import UserRepository


async def _create_test_user(session: AsyncSession, email: str) -> uuid.UUID:
    repo = UserRepository(session)
    user = await repo.create_user_with_defaults(
        email=email,
        password_hash="argon2-placeholder-hash",
        full_name="Ledger Tester",
    )
    await session.commit()
    return user.id


async def test_unbalanced_journal_entry_rejected(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """LedgerService must reject any journal entry where total debits != total credits."""
    async with db_session_factory() as session:
        user_id = await _create_test_user(session, "unbalanced@finpilot.ai")
        ledger = LedgerService(session)
        acct_a = await ledger.ensure_nominal_ledger_account(
            user_id=user_id,
            code="TEST_A",
            name="Test A",
            ledger_type="asset",
            currency="INR",
        )
        acct_b = await ledger.ensure_nominal_ledger_account(
            user_id=user_id,
            code="TEST_B",
            name="Test B",
            ledger_type="income",
            currency="INR",
        )

        with pytest.raises(FinancialIntegrityError, match="Unbalanced journal entry"):
            await ledger.post_journal_entry(
                user_id=user_id,
                reference_type="transaction",
                reference_id=uuid.uuid4(),
                description="Invalid unbalanced entry",
                lines=[
                    JournalLineInput(
                        ledger_account_id=acct_a.id,
                        currency="INR",
                        debit_amount=Decimal("500.00"),
                    ),
                    JournalLineInput(
                        ledger_account_id=acct_b.id,
                        currency="INR",
                        credit_amount=Decimal("450.00"),
                    ),
                ],
            )


async def test_double_sided_line_rejected(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Each journal line must be strictly single-sided (debit XOR credit)."""
    async with db_session_factory() as session:
        user_id = await _create_test_user(session, "doublesided@finpilot.ai")
        ledger = LedgerService(session)
        acct_a = await ledger.ensure_nominal_ledger_account(
            user_id=user_id,
            code="TEST_A",
            name="Test A",
            ledger_type="asset",
            currency="INR",
        )
        acct_b = await ledger.ensure_nominal_ledger_account(
            user_id=user_id,
            code="TEST_B",
            name="Test B",
            ledger_type="income",
            currency="INR",
        )

        with pytest.raises(FinancialIntegrityError, match="strictly either a debit or a credit"):
            await ledger.post_journal_entry(
                user_id=user_id,
                reference_type="transaction",
                reference_id=uuid.uuid4(),
                description="Invalid line",
                lines=[
                    JournalLineInput(
                        ledger_account_id=acct_a.id,
                        currency="INR",
                        debit_amount=Decimal("100.00"),
                        credit_amount=Decimal("100.00"),
                    ),
                    JournalLineInput(
                        ledger_account_id=acct_b.id,
                        currency="INR",
                        credit_amount=Decimal("100.00"),
                    ),
                ],
            )


async def test_reversal_entry_blocks_double_reversal_and_reconciles(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Reversal flips debits/credits, reconciles to zero, and prevents double reversal."""
    async with db_session_factory() as session:
        user_id = await _create_test_user(session, "reverse@finpilot.ai")
        acct_svc = AccountService(session)
        created, _ = await acct_svc.create_account(
            user_id=user_id,
            payload=AccountCreate(
                name="Primary Savings",
                account_type="savings",
                currency="INR",
                opening_balance=Decimal("2500.00"),
            ),
        )

        entries = list(
            (await session.execute(select(JournalEntry).where(JournalEntry.user_id == user_id)))
            .scalars()
            .all()
        )
        assert len(entries) == 1
        orig_entry = entries[0]

        ledger = LedgerService(session)
        rev_entry = await ledger.create_reversal_entry(
            user_id=user_id,
            original_entry_id=orig_entry.id,
            description="Reverse opening",
        )
        assert rev_entry.reverses_entry_id == orig_entry.id
        assert rev_entry.reference_type == "reversal"
        assert await ledger.get_ledger_balance(
            user_id=user_id, financial_account_id=created.id
        ) == Decimal("0.00")

        with pytest.raises(FinancialIntegrityError, match="already been reversed"):
            await ledger.create_reversal_entry(
                user_id=user_id,
                original_entry_id=orig_entry.id,
                description="Double reverse",
            )


async def test_reconciliation_detects_projection_discrepancy(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """BalanceService flags discrepancy if DB projection drifts from posted ledger."""
    async with db_session_factory() as session:
        user_id = await _create_test_user(session, "reconcile@finpilot.ai")
        acct_svc = AccountService(session)
        created, _ = await acct_svc.create_account(
            user_id=user_id,
            payload=AccountCreate(
                name="Cash Wallet",
                account_type="cash",
                currency="INR",
                opening_balance=Decimal("1000.00"),
            ),
        )

        bal_svc = BalanceService(session)
        clean_report = await bal_svc.get_reconciled_balance(user_id=user_id, account_id=created.id)
        assert clean_report.is_reconciled is True
        assert clean_report.discrepancy == Decimal("0.00")

        # Simulate out-of-band projection corruption
        orm_acct = (
            await session.execute(select(FinancialAccount).where(FinancialAccount.id == created.id))
        ).scalar_one()
        orm_acct.current_balance = Decimal("1500.00")
        await session.flush()

        drift_report = await bal_svc.get_reconciled_balance(user_id=user_id, account_id=created.id)
        assert drift_report.is_reconciled is False
        assert drift_report.ledger_balance == Decimal("1000.00")
        assert drift_report.discrepancy == Decimal("500.00")

"""Application services for FinancialAccount management and Balance reconciliation."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from sqlalchemy import delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import FinancialIntegrityError
from app.modules.accounts.exceptions import AccountHasHistoryError, AccountNotFoundError
from app.modules.accounts.models import FinancialAccount
from app.modules.accounts.repository import AccountRepository
from app.modules.accounts.schemas import (
    AccountBalanceResponse,
    AccountCreate,
    AccountResponse,
    AccountStatusLiteral,
    AccountTypeLiteral,
    AccountUpdate,
)
from app.modules.analytics.cache import invalidate_analytics_for_user
from app.modules.audit.service import AuditService
from app.modules.transactions.idempotency import IdempotencyService, compute_request_hash
from app.modules.transactions.ledger_service import JournalLineInput, LedgerService, quantize_money
from app.modules.transactions.models import JournalEntry, JournalEntryLine, LedgerAccount


def to_account_response(account: FinancialAccount) -> AccountResponse:
    """Convert FinancialAccount ORM entity to API DTO with liability metadata."""
    is_liability = account.account_type == "credit_card"
    outstanding_liability = (
        max(Decimal("0.00"), -account.current_balance) if is_liability else Decimal("0.00")
    )
    return AccountResponse(
        id=account.id,
        user_id=account.user_id,
        name=account.name,
        account_type=cast(AccountTypeLiteral, account.account_type),
        currency=account.currency,
        opening_balance=quantize_money(account.opening_balance),
        current_balance=quantize_money(account.current_balance),
        outstanding_liability=quantize_money(outstanding_liability),
        is_liability=is_liability,
        status=cast(AccountStatusLiteral, account.status),
        account_number_last_four=account.account_number_last_four,
        institution=account.institution,
        description=account.description,
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


class BalanceService:
    """Computes authoritative balances and reconciles projections against posted ledger lines."""

    def __init__(self, session: AsyncSession) -> None:
        self._account_repo = AccountRepository(session)
        self._ledger_service = LedgerService(session)

    async def get_reconciled_balance(
        self, *, user_id: UUID, account_id: UUID
    ) -> AccountBalanceResponse:
        """Compare transactional account projection against double-entry ledger balance."""
        account = await self._account_repo.get_by_id_for_user(
            account_id=account_id,
            user_id=user_id,
        )
        if account is None:
            raise AccountNotFoundError()

        ledger_balance = await self._ledger_service.get_ledger_balance(
            user_id=user_id,
            financial_account_id=account.id,
        )
        projection = quantize_money(account.current_balance)
        discrepancy = quantize_money(projection - ledger_balance)
        is_liability = account.account_type == "credit_card"
        outstanding_liability = (
            max(Decimal("0.00"), -projection) if is_liability else Decimal("0.00")
        )

        return AccountBalanceResponse(
            account_id=account.id,
            account_type=cast(AccountTypeLiteral, account.account_type),
            currency=account.currency,
            current_balance=projection,
            outstanding_liability=quantize_money(outstanding_liability),
            ledger_balance=ledger_balance,
            is_reconciled=(discrepancy == Decimal("0.00")),
            discrepancy=discrepancy,
            as_of=datetime.now(UTC),
        )


class AccountService:
    """Manages financial accounts, opening balance journal entries, archiving, and closure."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = AccountRepository(session)
        self._ledger = LedgerService(session)
        self._audit = AuditService(session)
        self._idempotency = IdempotencyService(session)

    async def create_account(
        self,
        *,
        user_id: UUID,
        payload: AccountCreate,
        idempotency_key: str | None = None,
    ) -> tuple[AccountResponse, bool]:
        """Create account + ledger node + opening balance journal entry atomically."""
        request_hash = ""
        if idempotency_key:
            request_hash = compute_request_hash(payload.model_dump(mode="json", exclude_unset=True))
            replay = await self._idempotency.get_replay_record(
                user_id=user_id,
                operation="create_account",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return AccountResponse.model_validate(replay.response_body["data"]), True

        is_credit_card = payload.account_type == "credit_card"
        opening = quantize_money(payload.opening_balance)
        # Credit card opening balance represents initial liability owed (negative signed balance)
        initial_projection = -opening if is_credit_card else opening

        account = FinancialAccount(
            user_id=user_id,
            name=payload.name,
            account_type=payload.account_type,
            currency=payload.currency,
            opening_balance=opening,
            current_balance=initial_projection,
            status="active",
            account_number_last_four=payload.account_number_last_four,
            institution=payload.institution,
            description=payload.description,
        )
        await self._repo.create(account)
        acct_ledger = await self._ledger.ensure_financial_ledger_account(
            user_id=user_id,
            financial_account=account,
        )

        if opening > Decimal("0.00"):
            equity_ledger = await self._ledger.ensure_nominal_ledger_account(
                user_id=user_id,
                code="OPENING_EQUITY",
                name="Opening Balance Equity",
                ledger_type="equity",
                currency=account.currency,
            )
            if is_credit_card:
                # Opening credit card debt: Debit Equity, Credit Credit Card Liability
                lines = [
                    JournalLineInput(
                        ledger_account_id=equity_ledger.id,
                        currency=account.currency,
                        debit_amount=opening,
                    ),
                    JournalLineInput(
                        ledger_account_id=acct_ledger.id,
                        currency=account.currency,
                        credit_amount=opening,
                    ),
                ]
            else:
                # Opening cash/bank asset: Debit Asset, Credit Opening Equity
                lines = [
                    JournalLineInput(
                        ledger_account_id=acct_ledger.id,
                        currency=account.currency,
                        debit_amount=opening,
                    ),
                    JournalLineInput(
                        ledger_account_id=equity_ledger.id,
                        currency=account.currency,
                        credit_amount=opening,
                    ),
                ]

            await self._ledger.post_journal_entry(
                user_id=user_id,
                reference_type="opening_balance",
                reference_id=account.id,
                description=f"Opening balance for {account.name}",
                lines=lines,
            )

        await self._audit.record(
            user_id=user_id,
            action="account.created",
            entity_type="financial_account",
            entity_id=account.id,
            metadata={
                "account_type": account.account_type,
                "currency": account.currency,
                "opening_balance": str(opening),
            },
        )

        response_dto = to_account_response(account)
        if idempotency_key:
            await self._idempotency.save_record(
                user_id=user_id,
                operation="create_account",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                status_code=201,
                response_body={"data": response_dto.model_dump(mode="json")},
                resource_id=account.id,
            )

        await self._session.commit()
        await invalidate_analytics_for_user(user_id)
        await self._session.refresh(account)
        return to_account_response(account), False

    async def list_accounts(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        account_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[AccountResponse], int]:
        """List user-owned accounts paginated."""
        rows, total = await self._repo.list_paginated(
            user_id=user_id,
            status=status,
            account_type=account_type,
            page=page,
            page_size=page_size,
        )
        return [to_account_response(r) for r in rows], total

    async def get_account(self, *, user_id: UUID, account_id: UUID) -> AccountResponse:
        """Fetch a single account belonging to user_id."""
        account = await self._repo.get_by_id_for_user(
            account_id=account_id,
            user_id=user_id,
        )
        if account is None:
            raise AccountNotFoundError()
        return to_account_response(account)

    async def update_account(
        self,
        *,
        user_id: UUID,
        account_id: UUID,
        payload: AccountUpdate,
    ) -> AccountResponse:
        """Update account metadata or transition status (archive/close)."""
        locked = await self._repo.get_many_for_update(
            account_ids=[account_id],
            user_id=user_id,
        )
        account = locked.get(account_id)
        if account is None:
            raise AccountNotFoundError()

        updates: dict[str, Any] = payload.model_dump(exclude_unset=True)
        if updates.get("status") == "closed" and account.current_balance != Decimal("0.00"):
            raise FinancialIntegrityError(
                "Account with non-zero balance cannot be closed. Transfer or settle balance first.",
                error_code="non_zero_account_closure",
            )

        for field, value in updates.items():
            setattr(account, field, value)

        if updates:
            await self._audit.record(
                user_id=user_id,
                action="account.updated",
                entity_type="financial_account",
                entity_id=account.id,
                metadata=updates,
            )
            await self._session.commit()
            await invalidate_analytics_for_user(user_id)
            await self._session.refresh(account)

        return to_account_response(account)

    async def delete_account(self, *, user_id: UUID, account_id: UUID) -> None:
        """Delete account only if zero transactions/transfers and zero balance; else reject."""
        locked = await self._repo.get_many_for_update(
            account_ids=[account_id],
            user_id=user_id,
        )
        account = locked.get(account_id)
        if account is None:
            raise AccountNotFoundError()

        if (
            account.current_balance != Decimal("0.00")
            or account.opening_balance != Decimal("0.00")
            or await self._repo.has_financial_history(account_id=account.id, user_id=user_id)
        ):
            raise AccountHasHistoryError()

        # Remove unused zero-posting LedgerAccount bound to this FinancialAccount before deletion
        await self._session.execute(
            sa_delete(LedgerAccount).where(
                LedgerAccount.financial_account_id == account.id,
                LedgerAccount.user_id == user_id,
                ~LedgerAccount.id.in_(
                    JournalEntryLine.__table__.select().with_only_columns(
                        JournalEntryLine.ledger_account_id
                    )
                ),
            )
        )
        # Clean up any journal entries with ref = account.id if none exist (safety guard)
        await self._session.execute(
            sa_delete(JournalEntry).where(
                JournalEntry.reference_id == account.id,
                JournalEntry.user_id == user_id,
                ~JournalEntry.id.in_(
                    JournalEntryLine.__table__.select().with_only_columns(
                        JournalEntryLine.journal_entry_id
                    )
                ),
            )
        )
        await self._repo.delete(account)
        await self._audit.record(
            user_id=user_id,
            action="account.deleted",
            entity_type="financial_account",
            entity_id=account_id,
            metadata={"name": account.name},
        )
        await self._session.commit()
        await invalidate_analytics_for_user(user_id)

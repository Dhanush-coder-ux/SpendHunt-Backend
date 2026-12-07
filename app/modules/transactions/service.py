"""Application services for Transactions, Transfers, and Double-Entry Ledger integration."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import FinancialIntegrityError
from app.modules.accounts.exceptions import (
    AccountInactiveOrArchivedError,
    AccountNotFoundError,
    CurrencyMismatchError,
    InsufficientBalanceError,
)
from app.modules.accounts.models import FinancialAccount
from app.modules.accounts.repository import AccountRepository
from app.modules.analytics.cache import invalidate_analytics_for_user
from app.modules.audit.service import AuditService
from app.modules.categories.exceptions import CategoryNotFoundError
from app.modules.categories.repository import CategoryRepository
from app.modules.transactions.exceptions import (
    CategoryTypeMismatchError,
    InvalidTransferAccountsError,
    TransactionAlreadyReversedError,
    TransactionNotFoundError,
)
from app.modules.transactions.idempotency import IdempotencyService, compute_request_hash
from app.modules.transactions.ledger_service import JournalLineInput, LedgerService, quantize_money
from app.modules.transactions.models import Transaction, Transfer
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.schemas import (
    TransactionCreate,
    TransactionResponse,
    TransactionStatisticsResponse,
    TransactionSummaryResponse,
    TransactionUpdate,
    TransferCreate,
    TransferResponse,
)


class TransactionService:
    """Handles income, expense, reversal, update, listing, and summary operations."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = TransactionRepository(session)
        self._account_repo = AccountRepository(session)
        self._category_repo = CategoryRepository(session)
        self._ledger = LedgerService(session)
        self._audit = AuditService(session)
        self._idempotency = IdempotencyService(session)

    async def _validate_category(
        self, *, user_id: UUID, category_id: UUID | None, transaction_type: str
    ) -> None:
        if category_id is None:
            return
        await self._category_repo.ensure_system_categories_seeded()
        category = await self._category_repo.get_accessible_by_id(
            category_id=category_id,
            user_id=user_id,
        )
        if category is None:
            raise CategoryNotFoundError()
        if category.category_type != transaction_type:
            raise CategoryTypeMismatchError(
                f"Category '{category.name}' ({category.category_type}) "
                f"cannot be used for a '{transaction_type}' transaction."
            )

    async def _post_transaction_entry(
        self,
        *,
        user_id: UUID,
        tx: Transaction,
        account: FinancialAccount,
    ) -> UUID:
        """Create double-entry JournalEntry and adjust account balance projection."""
        acct_ledger = await self._ledger.ensure_financial_ledger_account(
            user_id=user_id,
            financial_account=account,
        )
        amount = quantize_money(tx.amount)

        if tx.transaction_type == "income":
            nominal = await self._ledger.ensure_nominal_ledger_account(
                user_id=user_id,
                code="INCOME_NOMINAL",
                name="Income Summary",
                ledger_type="income",
                currency=account.currency,
            )
            lines = [
                JournalLineInput(
                    ledger_account_id=acct_ledger.id,
                    currency=account.currency,
                    debit_amount=amount,
                ),
                JournalLineInput(
                    ledger_account_id=nominal.id,
                    currency=account.currency,
                    credit_amount=amount,
                ),
            ]
            account.current_balance = quantize_money(account.current_balance + amount)
        elif tx.transaction_type == "expense":
            if (
                account.account_type != "credit_card"
                and quantize_money(account.current_balance) < amount
            ):
                raise InsufficientBalanceError()

            nominal = await self._ledger.ensure_nominal_ledger_account(
                user_id=user_id,
                code="EXPENSE_NOMINAL",
                name="Expense Summary",
                ledger_type="expense",
                currency=account.currency,
            )
            lines = [
                JournalLineInput(
                    ledger_account_id=nominal.id,
                    currency=account.currency,
                    debit_amount=amount,
                ),
                JournalLineInput(
                    ledger_account_id=acct_ledger.id,
                    currency=account.currency,
                    credit_amount=amount,
                ),
            ]
            account.current_balance = quantize_money(account.current_balance - amount)
        else:
            raise FinancialIntegrityError("Use the transfer endpoint for inter-account transfers.")

        entry = await self._ledger.post_journal_entry(
            user_id=user_id,
            reference_type="transaction",
            reference_id=tx.id,
            description=f"{tx.transaction_type.capitalize()}: {tx.description}",
            lines=lines,
            posted_at=tx.transaction_date,
        )
        return entry.id

    async def create_transaction(
        self,
        *,
        user_id: UUID,
        payload: TransactionCreate,
        idempotency_key: str | None = None,
        auto_commit: bool = True,
    ) -> tuple[TransactionResponse, bool]:
        """Create income/expense transaction with double-entry ledger & idempotency."""
        request_hash = ""
        if idempotency_key:
            request_hash = compute_request_hash(payload.model_dump(mode="json", exclude_unset=True))
            replay = await self._idempotency.get_replay_record(
                user_id=user_id,
                operation="create_transaction",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return TransactionResponse.model_validate(replay.response_body["data"]), True

        locked = await self._account_repo.get_many_for_update(
            account_ids=[payload.account_id],
            user_id=user_id,
        )
        account = locked.get(payload.account_id)
        if account is None:
            raise AccountNotFoundError()
        if account.status != "active":
            raise AccountInactiveOrArchivedError()
        if payload.currency is not None and payload.currency != account.currency:
            raise CurrencyMismatchError(
                f"Transaction currency '{payload.currency}' must match "
                f"account currency '{account.currency}'."
            )

        await self._validate_category(
            user_id=user_id,
            category_id=payload.category_id,
            transaction_type=payload.transaction_type,
        )

        tx = Transaction(
            user_id=user_id,
            account_id=account.id,
            category_id=payload.category_id,
            transaction_type=payload.transaction_type,
            amount=quantize_money(payload.amount),
            currency=account.currency,
            description=payload.description,
            merchant=payload.merchant or payload.description,
            transaction_date=payload.transaction_date,
            notes=payload.notes,
            reference_number=payload.reference_number,
            status="posted",
        )
        await self._repo.create_transaction(tx)
        entry_id = await self._post_transaction_entry(
            user_id=user_id,
            tx=tx,
            account=account,
        )
        tx.journal_entry_id = entry_id

        await self._audit.record(
            user_id=user_id,
            action="transaction.created",
            entity_type="transaction",
            entity_id=tx.id,
            metadata={
                "transaction_type": tx.transaction_type,
                "amount": str(tx.amount),
                "currency": tx.currency,
                "account_id": str(account.id),
            },
        )

        await self._session.flush()
        dto = await self._repo.get_enriched_by_id(transaction_id=tx.id, user_id=user_id)
        assert dto is not None

        if idempotency_key:
            await self._idempotency.save_record(
                user_id=user_id,
                operation="create_transaction",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                status_code=201,
                response_body={"data": dto.model_dump(mode="json")},
                resource_id=tx.id,
            )

        if auto_commit:
            await self._session.commit()
            await invalidate_analytics_for_user(user_id)
        return dto, False

    async def list_transactions(
        self,
        *,
        user_id: UUID,
        transaction_type: str | None = None,
        account_id: UUID | None = None,
        category_id: UUID | None = None,
        status: str | None = None,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        min_amount: Decimal | None = None,
        max_amount: Decimal | None = None,
        search: str | None = None,
        sort_by: str = "transaction_date",
        sort_order: str = "desc",
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[TransactionResponse], int]:
        """Return paginated, filtered transactions owned by user_id."""
        if account_id is not None:
            acct = await self._account_repo.get_by_id_for_user(
                account_id=account_id,
                user_id=user_id,
            )
            if acct is None:
                raise AccountNotFoundError()

        return await self._repo.list_filtered(
            user_id=user_id,
            transaction_type=transaction_type,
            account_id=account_id,
            category_id=category_id,
            status=status,
            start_date=start_date,
            end_date=end_date,
            min_amount=min_amount,
            max_amount=max_amount,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            page=page,
            page_size=page_size,
        )

    async def get_transaction(self, *, user_id: UUID, transaction_id: UUID) -> TransactionResponse:
        """Fetch single transaction strictly owned by user_id."""
        dto = await self._repo.get_enriched_by_id(
            transaction_id=transaction_id,
            user_id=user_id,
        )
        if dto is None:
            raise TransactionNotFoundError()
        return dto

    async def update_transaction(
        self,
        *,
        user_id: UUID,
        transaction_id: UUID,
        payload: TransactionUpdate,
    ) -> TransactionResponse:
        """Update transaction; amount adjustments use immutable ledger reversal + reposting."""
        tx = await self._repo.get_by_id_for_user(
            transaction_id=transaction_id,
            user_id=user_id,
            for_update=True,
        )
        if tx is None:
            raise TransactionNotFoundError()
        if tx.status == "reversed":
            raise TransactionAlreadyReversedError()
        if tx.transaction_type == "transfer":
            raise FinancialIntegrityError(
                "Transfers cannot be mutated directly. Reverse the transfer instead."
            )

        updates = payload.model_dump(exclude_unset=True)
        if "category_id" in updates:
            await self._validate_category(
                user_id=user_id,
                category_id=updates["category_id"],
                transaction_type=tx.transaction_type,
            )

        amount_changed = "amount" in updates and quantize_money(
            updates["amount"]
        ) != quantize_money(tx.amount)
        if amount_changed:
            locked = await self._account_repo.get_many_for_update(
                account_ids=[tx.account_id],
                user_id=user_id,
            )
            account = locked.get(tx.account_id)
            if account is None:
                raise AccountNotFoundError()
            if account.status != "active":
                raise AccountInactiveOrArchivedError()

            old_amount = quantize_money(tx.amount)
            # Revert original projection effect first
            if tx.transaction_type == "income":
                account.current_balance = quantize_money(account.current_balance - old_amount)
            else:
                account.current_balance = quantize_money(account.current_balance + old_amount)

            if tx.journal_entry_id is not None:
                await self._ledger.create_reversal_entry(
                    user_id=user_id,
                    original_entry_id=tx.journal_entry_id,
                    description=f"Reversal for amount adjustment on transaction {tx.id}",
                )

        for field, value in updates.items():
            setattr(tx, field, value)

        if amount_changed:
            locked_after = await self._account_repo.get_many_for_update(
                account_ids=[tx.account_id],
                user_id=user_id,
            )
            account = locked_after[tx.account_id]
            tx.journal_entry_id = await self._post_transaction_entry(
                user_id=user_id,
                tx=tx,
                account=account,
            )

        if updates:
            await self._audit.record(
                user_id=user_id,
                action="transaction.updated",
                entity_type="transaction",
                entity_id=tx.id,
                metadata=updates,
            )
            await self._session.commit()
        await invalidate_analytics_for_user(user_id)

        dto = await self._repo.get_enriched_by_id(transaction_id=tx.id, user_id=user_id)
        assert dto is not None
        return dto

    async def reverse_transaction(
        self, *, user_id: UUID, transaction_id: UUID
    ) -> TransactionResponse:
        """Reverse a posted transaction via immutable counter-journal entry."""
        tx = await self._repo.get_by_id_for_user(
            transaction_id=transaction_id,
            user_id=user_id,
            for_update=True,
        )
        if tx is None:
            raise TransactionNotFoundError()
        if tx.status == "reversed":
            raise TransactionAlreadyReversedError()

        account_ids = [tx.account_id]
        if tx.destination_account_id is not None:
            account_ids.append(tx.destination_account_id)

        locked = await self._account_repo.get_many_for_update(
            account_ids=account_ids,
            user_id=user_id,
        )
        source_acct = locked.get(tx.account_id)
        if source_acct is None:
            raise AccountNotFoundError()

        amount = quantize_money(tx.amount)

        if tx.transaction_type == "income":
            if (
                source_acct.account_type != "credit_card"
                and quantize_money(source_acct.current_balance) < amount
            ):
                raise InsufficientBalanceError(
                    "Cannot reverse income: reversing would result in negative asset balance."
                )
            source_acct.current_balance = quantize_money(source_acct.current_balance - amount)
        elif tx.transaction_type == "expense":
            source_acct.current_balance = quantize_money(source_acct.current_balance + amount)
        elif tx.transaction_type == "transfer":
            if tx.destination_account_id is None:
                raise FinancialIntegrityError("Transfer record missing destination account.")
            dest_acct = locked.get(tx.destination_account_id)
            if dest_acct is None:
                raise AccountNotFoundError()
            if (
                dest_acct.account_type != "credit_card"
                and quantize_money(dest_acct.current_balance) < amount
            ):
                raise InsufficientBalanceError(
                    "Cannot reverse transfer: destination account has insufficient funds."
                )
            dest_acct.current_balance = quantize_money(dest_acct.current_balance - amount)
            source_acct.current_balance = quantize_money(source_acct.current_balance + amount)

            if tx.transfer_id is not None:
                transfer = await self._repo.get_transfer_by_id_for_user(
                    transfer_id=tx.transfer_id,
                    user_id=user_id,
                    for_update=True,
                )
                if transfer is not None:
                    transfer.status = "reversed"

        if tx.journal_entry_id is not None:
            await self._ledger.create_reversal_entry(
                user_id=user_id,
                original_entry_id=tx.journal_entry_id,
                description=f"Reversal of {tx.transaction_type}: {tx.description}",
                posted_at=datetime.now(UTC),
            )

        tx.status = "reversed"
        await self._audit.record(
            user_id=user_id,
            action="transaction.reversed",
            entity_type="transaction",
            entity_id=tx.id,
            metadata={"amount": str(amount), "transaction_type": tx.transaction_type},
        )
        await self._session.commit()
        await invalidate_analytics_for_user(user_id)

        dto = await self._repo.get_enriched_by_id(transaction_id=tx.id, user_id=user_id)
        assert dto is not None
        return dto

    async def get_summary(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        account_id: UUID | None = None,
    ) -> TransactionSummaryResponse:
        """Return financial totals for transactions scoped to user_id."""
        if account_id is not None:
            acct = await self._account_repo.get_by_id_for_user(
                account_id=account_id,
                user_id=user_id,
            )
            if acct is None:
                raise AccountNotFoundError()
        return await self._repo.get_summary(
            user_id=user_id,
            currency=currency,
            start_date=start_date,
            end_date=end_date,
            account_id=account_id,
        )

    async def get_statistics(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> TransactionStatisticsResponse:
        """Return statistical averages, maximums, and category sums scoped to user_id."""
        return await self._repo.get_statistics(
            user_id=user_id,
            currency=currency,
            start_date=start_date,
            end_date=end_date,
        )


class TransferService:
    """Executes atomic inter-account transfers with sorted row locks & double-entry ledger."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = TransactionRepository(session)
        self._account_repo = AccountRepository(session)
        self._ledger = LedgerService(session)
        self._audit = AuditService(session)
        self._idempotency = IdempotencyService(session)

    async def execute_transfer(
        self,
        *,
        user_id: UUID,
        payload: TransferCreate,
        idempotency_key: str | None = None,
        auto_commit: bool = True,
    ) -> tuple[TransferResponse, bool]:
        """Atomically debit source account, credit destination account, and post journal entry."""
        if payload.source_account_id == payload.destination_account_id:
            raise InvalidTransferAccountsError()

        request_hash = ""
        if idempotency_key:
            request_hash = compute_request_hash(payload.model_dump(mode="json", exclude_unset=True))
            replay = await self._idempotency.get_replay_record(
                user_id=user_id,
                operation="create_transfer",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return TransferResponse.model_validate(replay.response_body["data"]), True

        # Acquire row-level locks in deterministic sorted UUID order to prevent deadlocks
        locked = await self._account_repo.get_many_for_update(
            account_ids=[payload.source_account_id, payload.destination_account_id],
            user_id=user_id,
        )
        source = locked.get(payload.source_account_id)
        dest = locked.get(payload.destination_account_id)
        if source is None or dest is None:
            raise AccountNotFoundError("Source or destination account not found.")

        if source.status != "active" or dest.status != "active":
            raise AccountInactiveOrArchivedError(
                "Both source and destination accounts must be active."
            )

        if source.currency != dest.currency:
            raise CurrencyMismatchError(
                f"Cannot transfer between {source.currency} and {dest.currency} accounts."
            )

        amount = quantize_money(payload.amount)
        if source.account_type != "credit_card" and quantize_money(source.current_balance) < amount:
            raise InsufficientBalanceError()

        transfer = Transfer(
            user_id=user_id,
            source_account_id=source.id,
            destination_account_id=dest.id,
            amount=amount,
            currency=source.currency,
            description=payload.description,
            status="completed",
        )
        await self._repo.create_transfer(transfer)

        source_ledger = await self._ledger.ensure_financial_ledger_account(
            user_id=user_id,
            financial_account=source,
        )
        dest_ledger = await self._ledger.ensure_financial_ledger_account(
            user_id=user_id,
            financial_account=dest,
        )
        entry = await self._ledger.post_journal_entry(
            user_id=user_id,
            reference_type="transfer",
            reference_id=transfer.id,
            description=f"Transfer: {source.name} -> {dest.name}",
            posted_at=payload.transaction_date,
            lines=[
                JournalLineInput(
                    ledger_account_id=dest_ledger.id,
                    currency=source.currency,
                    debit_amount=amount,
                ),
                JournalLineInput(
                    ledger_account_id=source_ledger.id,
                    currency=source.currency,
                    credit_amount=amount,
                ),
            ],
        )

        tx = Transaction(
            user_id=user_id,
            account_id=source.id,
            destination_account_id=dest.id,
            transfer_id=transfer.id,
            transaction_type="transfer",
            amount=amount,
            currency=source.currency,
            description=payload.description,
            merchant=dest.name,
            transaction_date=payload.transaction_date,
            notes=payload.notes,
            reference_number=payload.reference_number,
            status="posted",
            journal_entry_id=entry.id,
        )
        await self._repo.create_transaction(tx)

        source.current_balance = quantize_money(source.current_balance - amount)
        dest.current_balance = quantize_money(dest.current_balance + amount)

        await self._audit.record(
            user_id=user_id,
            action="transfer.completed",
            entity_type="transfer",
            entity_id=transfer.id,
            metadata={
                "source_account_id": str(source.id),
                "destination_account_id": str(dest.id),
                "amount": str(amount),
                "currency": source.currency,
            },
        )

        dto = TransferResponse(
            transfer_id=transfer.id,
            source_account_id=source.id,
            destination_account_id=dest.id,
            amount=amount,
            currency=source.currency,
            description=transfer.description,
            status="completed",
            transaction_id=tx.id,
            journal_entry_id=entry.id,
            created_at=transfer.created_at,
        )

        if idempotency_key:
            await self._idempotency.save_record(
                user_id=user_id,
                operation="create_transfer",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                status_code=201,
                response_body={"data": dto.model_dump(mode="json")},
                resource_id=transfer.id,
            )

        if auto_commit:
            await self._session.commit()
            await invalidate_analytics_for_user(user_id)
        return dto, False

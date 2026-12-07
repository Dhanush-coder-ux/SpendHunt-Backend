"""Tenant-isolated repository for transactions, transfers, and SQL aggregations."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.accounts.models import FinancialAccount
from app.modules.categories.models import TransactionCategory
from app.modules.transactions.models import Transaction, Transfer
from app.modules.transactions.schemas import (
    CategoryStatItem,
    TransactionResponse,
    TransactionStatisticsResponse,
    TransactionSummaryResponse,
)


class TransactionRepository:
    """Data access layer for transactions, transfers, and filtered queries."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_transaction(self, tx: Transaction) -> Transaction:
        """Persist a new Transaction record."""
        self._session.add(tx)
        await self._session.flush()
        return tx

    async def create_transfer(self, transfer: Transfer) -> Transfer:
        """Persist a new Transfer record."""
        self._session.add(transfer)
        await self._session.flush()
        return transfer

    async def get_by_id_for_user(
        self,
        *,
        transaction_id: UUID,
        user_id: UUID,
        for_update: bool = False,
    ) -> Transaction | None:
        """Fetch Transaction strictly scoped to user_id."""
        stmt = select(Transaction).where(
            Transaction.id == transaction_id,
            Transaction.user_id == user_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_transfer_by_id_for_user(
        self,
        *,
        transfer_id: UUID,
        user_id: UUID,
        for_update: bool = False,
    ) -> Transfer | None:
        """Fetch Transfer strictly scoped to user_id."""
        stmt = select(Transfer).where(
            Transfer.id == transfer_id,
            Transfer.user_id == user_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_enriched_by_id(
        self, *, transaction_id: UUID, user_id: UUID
    ) -> TransactionResponse | None:
        """Fetch single transaction with account and category names."""
        src_acct = aliased(FinancialAccount)
        dst_acct = aliased(FinancialAccount)

        stmt = (
            select(
                Transaction,
                src_acct.name.label("account_name"),
                dst_acct.name.label("destination_account_name"),
                TransactionCategory.name.label("category_name"),
            )
            .join(src_acct, Transaction.account_id == src_acct.id)
            .outerjoin(dst_acct, Transaction.destination_account_id == dst_acct.id)
            .outerjoin(TransactionCategory, Transaction.category_id == TransactionCategory.id)
            .where(Transaction.id == transaction_id, Transaction.user_id == user_id)
        )
        row = (await self._session.execute(stmt)).first()
        if row is None:
            return None
        return self._row_to_dto(row[0], row[1], row[2], row[3])

    async def list_filtered(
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
        """List user-owned transactions with filters, search, sorting, and pagination."""
        src_acct = aliased(FinancialAccount)
        dst_acct = aliased(FinancialAccount)

        base_filter = [Transaction.user_id == user_id]
        if transaction_type is not None:
            base_filter.append(Transaction.transaction_type == transaction_type)
        if account_id is not None:
            base_filter.append(
                or_(
                    Transaction.account_id == account_id,
                    Transaction.destination_account_id == account_id,
                )
            )
        if category_id is not None:
            base_filter.append(Transaction.category_id == category_id)
        if status is not None:
            base_filter.append(Transaction.status == status)
        if start_date is not None:
            base_filter.append(Transaction.transaction_date >= start_date)
        if end_date is not None:
            base_filter.append(Transaction.transaction_date <= end_date)
        if min_amount is not None:
            base_filter.append(Transaction.amount >= min_amount)
        if max_amount is not None:
            base_filter.append(Transaction.amount <= max_amount)
        if search:
            pattern = f"%{search.strip()}%"
            base_filter.append(
                or_(
                    Transaction.description.ilike(pattern),
                    Transaction.merchant.ilike(pattern),
                    Transaction.notes.ilike(pattern),
                    Transaction.reference_number.ilike(pattern),
                )
            )

        count_stmt = select(func.count(Transaction.id)).where(*base_filter)
        total_items = int((await self._session.execute(count_stmt)).scalar_one())

        sort_column_map = {
            "transaction_date": Transaction.transaction_date,
            "amount": Transaction.amount,
            "created_at": Transaction.created_at,
        }
        sort_col = sort_column_map.get(sort_by, Transaction.transaction_date)
        order_expr = asc(sort_col) if sort_order == "asc" else desc(sort_col)

        stmt = (
            select(
                Transaction,
                src_acct.name.label("account_name"),
                dst_acct.name.label("destination_account_name"),
                TransactionCategory.name.label("category_name"),
            )
            .join(src_acct, Transaction.account_id == src_acct.id)
            .outerjoin(dst_acct, Transaction.destination_account_id == dst_acct.id)
            .outerjoin(TransactionCategory, Transaction.category_id == TransactionCategory.id)
            .where(*base_filter)
            .order_by(order_expr, desc(Transaction.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self._session.execute(stmt)).all()
        items = [self._row_to_dto(r[0], r[1], r[2], r[3]) for r in rows]
        return items, total_items

    async def get_summary(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        account_id: UUID | None = None,
    ) -> TransactionSummaryResponse:
        """Compute posted income, expense, net cash flow, and transfer aggregates in SQL."""
        conditions = [
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.currency == currency,
        ]
        if start_date is not None:
            conditions.append(Transaction.transaction_date >= start_date)
        if end_date is not None:
            conditions.append(Transaction.transaction_date <= end_date)
        if account_id is not None:
            conditions.append(
                or_(
                    Transaction.account_id == account_id,
                    Transaction.destination_account_id == account_id,
                )
            )

        stmt = (
            select(
                Transaction.transaction_type,
                func.coalesce(func.sum(Transaction.amount), Decimal("0.00")),
                func.count(Transaction.id),
            )
            .where(*conditions)
            .group_by(Transaction.transaction_type)
        )
        rows = (await self._session.execute(stmt)).all()

        totals = {
            "income": Decimal("0.00"),
            "expense": Decimal("0.00"),
            "transfer": Decimal("0.00"),
        }
        counts = {"income": 0, "expense": 0, "transfer": 0}
        for tx_type, total_amt, cnt in rows:
            totals[str(tx_type)] = Decimal(str(total_amt)).quantize(Decimal("0.01"))
            counts[str(tx_type)] = int(cnt)

        return TransactionSummaryResponse(
            currency=currency,
            total_income=totals["income"],
            total_expenses=totals["expense"],
            net_cash_flow=(totals["income"] - totals["expense"]).quantize(Decimal("0.01")),
            total_transfers=totals["transfer"],
            income_count=counts["income"],
            expense_count=counts["expense"],
            transfer_count=counts["transfer"],
        )

    async def get_statistics(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> TransactionStatisticsResponse:
        """Compute averages, extremes, and category totals excluding internal transfers."""
        base_cond = [
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.currency == currency,
            Transaction.transaction_type.in_(["income", "expense"]),
        ]
        if start_date is not None:
            base_cond.append(Transaction.transaction_date >= start_date)
        if end_date is not None:
            base_cond.append(Transaction.transaction_date <= end_date)

        agg_stmt = (
            select(
                Transaction.transaction_type,
                func.coalesce(func.avg(Transaction.amount), Decimal("0.00")),
                func.coalesce(func.max(Transaction.amount), Decimal("0.00")),
            )
            .where(*base_cond)
            .group_by(Transaction.transaction_type)
        )
        agg_rows = (await self._session.execute(agg_stmt)).all()
        stats_map: dict[str, tuple[Decimal, Decimal]] = {}
        for tx_type, avg_val, max_val in agg_rows:
            stats_map[str(tx_type)] = (
                Decimal(str(avg_val)).quantize(Decimal("0.01")),
                Decimal(str(max_val)).quantize(Decimal("0.01")),
            )

        cat_stmt = (
            select(
                Transaction.category_id,
                func.coalesce(TransactionCategory.name, "Uncategorized"),
                Transaction.transaction_type,
                func.coalesce(func.sum(Transaction.amount), Decimal("0.00")),
                func.count(Transaction.id),
            )
            .outerjoin(TransactionCategory, Transaction.category_id == TransactionCategory.id)
            .where(*base_cond)
            .group_by(
                Transaction.category_id,
                TransactionCategory.name,
                Transaction.transaction_type,
            )
            .order_by(desc(func.sum(Transaction.amount)))
        )
        cat_rows = (await self._session.execute(cat_stmt)).all()

        category_totals = [
            CategoryStatItem(
                category_id=cat_id,
                category_name=str(cat_name),
                transaction_type=tx_type,
                total_amount=Decimal(str(total_amt)).quantize(Decimal("0.01")),
                transaction_count=int(cnt),
            )
            for cat_id, cat_name, tx_type, total_amt, cnt in cat_rows
        ]

        avg_exp, max_exp = stats_map.get("expense", (Decimal("0.00"), Decimal("0.00")))
        avg_inc, max_inc = stats_map.get("income", (Decimal("0.00"), Decimal("0.00")))

        return TransactionStatisticsResponse(
            currency=currency,
            average_expense=avg_exp,
            largest_expense=max_exp,
            average_income=avg_inc,
            largest_income=max_inc,
            category_totals=category_totals,
        )

    @staticmethod
    def _row_to_dto(
        tx: Transaction,
        account_name: str | None,
        destination_account_name: str | None,
        category_name: str | None,
    ) -> TransactionResponse:
        return TransactionResponse(
            id=tx.id,
            user_id=tx.user_id,
            account_id=tx.account_id,
            account_name=account_name,
            destination_account_id=tx.destination_account_id,
            destination_account_name=destination_account_name,
            transfer_id=tx.transfer_id,
            category_id=tx.category_id,
            category_name=category_name,
            transaction_type=tx.transaction_type,
            amount=Decimal(str(tx.amount)).quantize(Decimal("0.01")),
            currency=tx.currency,
            description=tx.description,
            merchant=tx.merchant,
            transaction_date=tx.transaction_date,
            notes=tx.notes,
            reference_number=tx.reference_number,
            status=tx.status,
            journal_entry_id=tx.journal_entry_id,
            created_at=tx.created_at,
            updated_at=tx.updated_at,
        )

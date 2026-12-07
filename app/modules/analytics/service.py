"""FinancialSummaryService performing deterministic Decimal/SQL calculations."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.core.exceptions import ValidationError
from app.modules.accounts.models import FinancialAccount
from app.modules.analytics.cache import AnalyticsCache
from app.modules.analytics.cashflow import CashFlowIntelligenceService
from app.modules.analytics.net_worth import NetWorthService
from app.modules.analytics.schemas import (
    AccountBreakdownItem,
    AccountBreakdownResponse,
    BudgetPerformanceAnalyticsResponse,
    CashFlowHistoryResponse,
    CashFlowPoint,
    CashFlowResponse,
    CashFlowUpcomingResponse,
    CategoryBreakdownItem,
    CategoryBreakdownResponse,
    DateRangeWindow,
    FinancialObligationsAnalyticsResponse,
    FinancialOverviewResponse,
    FlowSummaryResponse,
    GranularityLiteral,
    InvestmentPerformanceAnalyticsResponse,
    LoanLiabilitiesAnalyticsResponse,
    LoanTypeLiabilityItem,
    NetWorthBreakdownResponse,
    NetWorthHistoryResponse,
    NetWorthResponse,
    PeriodLiteral,
    RecurringExpensesAnalyticsResponse,
    SavingsProgressAnalyticsResponse,
    SpendingAnomaliesResponse,
    SpendingCategoriesResponse,
    SpendingMerchantsResponse,
    SpendingOverviewResponse,
    SpendingTrendsResponse,
)
from app.modules.analytics.spending import SpendingIntelligenceService
from app.modules.budgets.service import BudgetService
from app.modules.categories.models import TransactionCategory
from app.modules.investments.service import InvestmentService
from app.modules.loans.repository import LoanRepository
from app.modules.loans.service import LoanService
from app.modules.savings.service import SavingsService
from app.modules.subscriptions.service import SubscriptionService
from app.modules.transactions.models import Transaction


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTIZE)


def resolve_date_window(
    *,
    period: PeriodLiteral,
    start_date: datetime | None,
    end_date: datetime | None,
) -> DateRangeWindow:
    """Resolve daily/weekly/monthly/yearly/custom UTC time window cleanly."""
    now = datetime.now(UTC)

    if period == "custom":
        if start_date is None or end_date is None:
            raise ValidationError("start_date and end_date are required when period='custom'.")
        s = start_date if start_date.tzinfo else start_date.replace(tzinfo=UTC)
        e = end_date if end_date.tzinfo else end_date.replace(tzinfo=UTC)
        if s > e:
            raise ValidationError("start_date must be earlier than or equal to end_date.")
        return DateRangeWindow(period=period, start_date=s, end_date=e)

    end = end_date if end_date is not None else now
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)

    if period == "daily":
        start = end.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "weekly":
        start = (end - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "monthly":
        start = end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:  # yearly
        start = end.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)

    return DateRangeWindow(period=period, start_date=start, end_date=end)


class FinancialSummaryService:
    """Computes authoritative financial metrics strictly from posted SQL records."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _get_balance_totals(
        self, *, user_id: UUID, currency: str
    ) -> tuple[Decimal, Decimal, Decimal, int]:
        stmt = select(FinancialAccount).where(
            FinancialAccount.user_id == user_id,
            FinancialAccount.currency == currency,
            FinancialAccount.status != "closed",
        )
        accounts = list((await self._session.execute(stmt)).scalars().all())

        cash_and_bank = Decimal("0.00")
        cc_liabilities = Decimal("0.00")
        active_count = 0
        for acct in accounts:
            if acct.status == "active":
                active_count += 1
            bal = _quantize(Decimal(str(acct.current_balance)))
            if acct.account_type == "credit_card":
                cc_liabilities += max(Decimal("0.00"), -bal)
            else:
                cash_and_bank += bal

        cash_and_bank = _quantize(cash_and_bank)
        cc_liabilities = _quantize(cc_liabilities)
        net_available = _quantize(cash_and_bank - cc_liabilities)
        return cash_and_bank, cc_liabilities, net_available, active_count

    async def _get_period_income_expense(
        self,
        *,
        user_id: UUID,
        currency: str,
        window: DateRangeWindow,
    ) -> tuple[Decimal, Decimal]:
        stmt = (
            select(
                Transaction.transaction_type,
                func.coalesce(func.sum(Transaction.amount), Decimal("0.00")),
            )
            .where(
                Transaction.user_id == user_id,
                Transaction.status == "posted",
                Transaction.currency == currency,
                Transaction.transaction_type.in_(["income", "expense"]),
                Transaction.transaction_date >= window.start_date,
                Transaction.transaction_date <= window.end_date,
            )
            .group_by(Transaction.transaction_type)
        )
        rows = (await self._session.execute(stmt)).all()
        totals = {"income": Decimal("0.00"), "expense": Decimal("0.00")}
        for tx_type, total in rows:
            totals[str(tx_type)] = _quantize(Decimal(str(total)))
        return totals["income"], totals["expense"]

    async def get_overview(
        self,
        *,
        user_id: UUID,
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> FinancialOverviewResponse:
        """Compute full financial overview distinguishing cash flow from balance sheet net worth."""
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        total_income, total_expenses = await self._get_period_income_expense(
            user_id=user_id,
            currency=currency,
            window=window,
        )
        net_cash_flow = _quantize(total_income - total_expenses)
        savings_rate = (
            _quantize((net_cash_flow / total_income) * Decimal("100.00"))
            if total_income > Decimal("0.00")
            else Decimal("0.00")
        )
        cash_bank, cc_liabilities, net_available, active_count = await self._get_balance_totals(
            user_id=user_id,
            currency=currency,
        )
        nw = await NetWorthService(self._session).get_net_worth(user_id=user_id, currency=currency)
        budgets_ov = await BudgetService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        loans_ov = await LoanService(self._session).get_overview(user_id=user_id, currency=currency)
        subs_ov = await SubscriptionService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        recurring_monthly = _quantize(loans_ov.total_monthly_emi + subs_ov.monthly_recurring_total)
        return FinancialOverviewResponse(
            currency=currency,
            window=window,
            total_income=total_income,
            total_expenses=total_expenses,
            net_cash_flow=net_cash_flow,
            savings_rate_percent=savings_rate,
            total_cash_and_bank_balance=cash_bank,
            credit_card_liabilities=cc_liabilities,
            net_available_balance=net_available,
            active_accounts_count=active_count,
            investment_value=nw.investment_value,
            loan_outstanding=nw.loan_outstanding,
            total_assets=nw.total_assets,
            total_liabilities=nw.total_liabilities,
            net_worth=nw.net_worth,
            monthly_savings=net_cash_flow,
            budget_utilization_percent=budgets_ov.overall_utilization_percent,
            recurring_obligations_monthly=recurring_monthly,
            accounting_notes=nw.accounting_notes,
        )

    async def get_flow_summary(
        self,
        *,
        user_id: UUID,
        flow_type: Literal["income", "expense"],
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> FlowSummaryResponse:
        """Compute SQL totals, counts, average, and maximum for income or expense."""
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        stmt = select(
            func.coalesce(func.sum(Transaction.amount), Decimal("0.00")),
            func.count(Transaction.id),
            func.coalesce(func.avg(Transaction.amount), Decimal("0.00")),
            func.coalesce(func.max(Transaction.amount), Decimal("0.00")),
        ).where(
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.currency == currency,
            Transaction.transaction_type == flow_type,
            Transaction.transaction_date >= window.start_date,
            Transaction.transaction_date <= window.end_date,
        )
        row = (await self._session.execute(stmt)).one()
        return FlowSummaryResponse(
            currency=currency,
            flow_type=flow_type,
            window=window,
            total_amount=_quantize(Decimal(str(row[0]))),
            transaction_count=int(row[1]),
            average_amount=_quantize(Decimal(str(row[2]))),
            largest_amount=_quantize(Decimal(str(row[3]))),
        )

    async def get_cashflow(
        self,
        *,
        user_id: UUID,
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> CashFlowResponse:
        """Compute time-bucketed cash flow series excluding internal transfers."""
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        stmt = (
            select(
                Transaction.transaction_date,
                Transaction.transaction_type,
                Transaction.amount,
            )
            .where(
                Transaction.user_id == user_id,
                Transaction.status == "posted",
                Transaction.currency == currency,
                Transaction.transaction_type.in_(["income", "expense"]),
                Transaction.transaction_date >= window.start_date,
                Transaction.transaction_date <= window.end_date,
            )
            .order_by(Transaction.transaction_date.asc())
        )
        rows = (await self._session.execute(stmt)).all()

        buckets: dict[str, dict[str, Decimal]] = defaultdict(
            lambda: {"income": Decimal("0.00"), "expense": Decimal("0.00")}
        )
        total_income = Decimal("0.00")
        total_expenses = Decimal("0.00")

        use_monthly_bucket = period == "yearly"
        for tx_dt, tx_type, amt in rows:
            dec_amt = _quantize(Decimal(str(amt)))
            label = tx_dt.strftime("%Y-%m") if use_monthly_bucket else tx_dt.strftime("%Y-%m-%d")
            buckets[label][str(tx_type)] += dec_amt
            if tx_type == "income":
                total_income += dec_amt
            else:
                total_expenses += dec_amt

        series = [
            CashFlowPoint(
                bucket_label=label,
                income=_quantize(vals["income"]),
                expenses=_quantize(vals["expense"]),
                net_cash_flow=_quantize(vals["income"] - vals["expense"]),
            )
            for label, vals in sorted(buckets.items())
        ]

        net_cf = _quantize(total_income - total_expenses)
        rate = (
            _quantize((net_cf / total_income) * Decimal("100.00"))
            if total_income > Decimal("0.00")
            else Decimal("0.00")
        )
        return CashFlowResponse(
            currency=currency,
            window=window,
            total_income=_quantize(total_income),
            total_expenses=_quantize(total_expenses),
            net_cash_flow=net_cf,
            savings_rate_percent=rate,
            data_type="actual",
            series=series,
        )

    async def get_net_worth(self, *, user_id: UUID, currency: str) -> NetWorthResponse:
        cache = AnalyticsCache()
        cached = await cache.get_json(user_id=user_id, namespace="net_worth", key_suffix=currency)
        if cached is not None:
            return NetWorthResponse.model_validate(cached)
        res = await NetWorthService(self._session).get_net_worth(user_id=user_id, currency=currency)
        await cache.set_json(
            user_id=user_id,
            namespace="net_worth",
            key_suffix=currency,
            payload=res.model_dump(mode="json"),
        )
        return res

    async def get_net_worth_history(
        self, *, user_id: UUID, currency: str, months: int
    ) -> NetWorthHistoryResponse:
        return await NetWorthService(self._session).get_net_worth_history(
            user_id=user_id, currency=currency, months=months
        )

    async def get_net_worth_breakdown(
        self, *, user_id: UUID, currency: str
    ) -> NetWorthBreakdownResponse:
        return await NetWorthService(self._session).get_net_worth_breakdown(
            user_id=user_id, currency=currency
        )

    async def get_spending_overview(
        self,
        *,
        user_id: UUID,
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> SpendingOverviewResponse:
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        return await SpendingIntelligenceService(self._session).get_spending_overview(
            user_id=user_id, currency=currency, window=window
        )

    async def get_spending_trends(
        self,
        *,
        user_id: UUID,
        currency: str,
        period: PeriodLiteral,
        granularity: GranularityLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> SpendingTrendsResponse:
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        return await SpendingIntelligenceService(self._session).get_spending_trends(
            user_id=user_id, currency=currency, window=window, granularity=granularity
        )

    async def get_spending_categories(
        self,
        *,
        user_id: UUID,
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> SpendingCategoriesResponse:
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        return await SpendingIntelligenceService(self._session).get_spending_categories(
            user_id=user_id, currency=currency, window=window
        )

    async def get_spending_merchants(
        self,
        *,
        user_id: UUID,
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
        limit: int,
    ) -> SpendingMerchantsResponse:
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        return await SpendingIntelligenceService(self._session).get_spending_merchants(
            user_id=user_id, currency=currency, window=window, limit=limit
        )

    async def get_spending_anomalies(
        self,
        *,
        user_id: UUID,
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> SpendingAnomaliesResponse:
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        return await SpendingIntelligenceService(self._session).detect_spending_anomalies(
            user_id=user_id, currency=currency, window=window
        )

    async def get_cashflow_history(
        self, *, user_id: UUID, currency: str, months: int
    ) -> CashFlowHistoryResponse:
        return await CashFlowIntelligenceService(self._session).get_cashflow_history(
            user_id=user_id, currency=currency, months=months
        )

    async def get_cashflow_upcoming(
        self, *, user_id: UUID, currency: str, days_ahead: int
    ) -> CashFlowUpcomingResponse:
        return await CashFlowIntelligenceService(self._session).get_upcoming_obligations(
            user_id=user_id, currency=currency, days_ahead=days_ahead
        )

    async def get_category_breakdown(
        self,
        *,
        user_id: UUID,
        transaction_type: Literal["income", "expense"],
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> CategoryBreakdownResponse:
        """Compute category totals and exact Decimal percentage share."""
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        stmt = (
            select(
                Transaction.category_id,
                func.coalesce(TransactionCategory.name, "Uncategorized"),
                func.coalesce(func.sum(Transaction.amount), Decimal("0.00")),
                func.count(Transaction.id),
            )
            .outerjoin(TransactionCategory, Transaction.category_id == TransactionCategory.id)
            .where(
                Transaction.user_id == user_id,
                Transaction.status == "posted",
                Transaction.currency == currency,
                Transaction.transaction_type == transaction_type,
                Transaction.transaction_date >= window.start_date,
                Transaction.transaction_date <= window.end_date,
            )
            .group_by(Transaction.category_id, TransactionCategory.name)
            .order_by(desc(func.sum(Transaction.amount)))
        )
        rows = (await self._session.execute(stmt)).all()
        grand_total = _quantize(sum((Decimal(str(r[2])) for r in rows), Decimal("0.00")))

        items = []
        for cat_id, cat_name, raw_sum, cnt in rows:
            cat_sum = _quantize(Decimal(str(raw_sum)))
            pct = (
                _quantize((cat_sum / grand_total) * Decimal("100.00"))
                if grand_total > Decimal("0.00")
                else Decimal("0.00")
            )
            items.append(
                CategoryBreakdownItem(
                    category_id=cat_id,
                    category_name=str(cat_name),
                    category_type=transaction_type,
                    total_amount=cat_sum,
                    percentage=pct,
                    transaction_count=int(cnt),
                )
            )

        return CategoryBreakdownResponse(
            currency=currency,
            transaction_type=transaction_type,
            window=window,
            total_amount=grand_total,
            items=items,
        )

    async def get_account_breakdown(
        self,
        *,
        user_id: UUID,
        currency: str,
        period: PeriodLiteral,
        start_date: datetime | None,
        end_date: datetime | None,
    ) -> AccountBreakdownResponse:
        """Compute balance, liability, and period activity per user-owned account."""
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)

        acct_stmt = (
            select(FinancialAccount)
            .where(
                FinancialAccount.user_id == user_id,
                FinancialAccount.currency == currency,
                FinancialAccount.status != "closed",
            )
            .order_by(FinancialAccount.created_at.asc())
        )
        accounts = list((await self._session.execute(acct_stmt)).scalars().all())

        flow_stmt = (
            select(
                Transaction.account_id,
                Transaction.transaction_type,
                func.coalesce(func.sum(Transaction.amount), Decimal("0.00")),
            )
            .where(
                Transaction.user_id == user_id,
                Transaction.status == "posted",
                Transaction.currency == currency,
                Transaction.transaction_type.in_(["income", "expense"]),
                Transaction.transaction_date >= window.start_date,
                Transaction.transaction_date <= window.end_date,
            )
            .group_by(Transaction.account_id, Transaction.transaction_type)
        )
        flow_rows = (await self._session.execute(flow_stmt)).all()
        flow_map: dict[UUID, dict[str, Decimal]] = defaultdict(
            lambda: {"income": Decimal("0.00"), "expense": Decimal("0.00")}
        )
        for acct_id, tx_type, amt in flow_rows:
            flow_map[acct_id][str(tx_type)] = _quantize(Decimal(str(amt)))

        cash_bank = Decimal("0.00")
        cc_liabilities = Decimal("0.00")
        breakdown_items: list[AccountBreakdownItem] = []

        for acct in accounts:
            bal = _quantize(Decimal(str(acct.current_balance)))
            is_cc = acct.account_type == "credit_card"
            liability = _quantize(max(Decimal("0.00"), -bal)) if is_cc else Decimal("0.00")
            if is_cc:
                cc_liabilities += liability
            else:
                cash_bank += bal

            acct_flows = flow_map[acct.id]
            breakdown_items.append(
                AccountBreakdownItem(
                    account_id=acct.id,
                    name=acct.name,
                    account_type=acct.account_type,
                    status=acct.status,
                    currency=acct.currency,
                    current_balance=bal,
                    outstanding_liability=liability,
                    period_income=acct_flows["income"],
                    period_expenses=acct_flows["expense"],
                )
            )

        cash_bank = _quantize(cash_bank)
        cc_liabilities = _quantize(cc_liabilities)
        net_available = _quantize(cash_bank - cc_liabilities)

        return AccountBreakdownResponse(
            currency=currency,
            window=window,
            total_cash_and_bank_balance=cash_bank,
            credit_card_liabilities=cc_liabilities,
            net_available_balance=net_available,
            accounts=breakdown_items,
        )

    async def get_budget_performance(
        self, *, user_id: UUID, currency: str
    ) -> BudgetPerformanceAnalyticsResponse:
        overview = await BudgetService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        return BudgetPerformanceAnalyticsResponse(
            currency=overview.currency,
            active_budgets_count=overview.active_budgets_count,
            total_budgeted_amount=overview.total_budgeted_amount,
            deduplicated_total_spent=overview.deduplicated_total_spent,
            total_remaining_amount=overview.total_remaining_amount,
            overall_utilization_percent=overview.overall_utilization_percent,
            threshold_breached_count=overview.threshold_breached_count,
            exceeded_count=overview.exceeded_count,
            budgets=overview.budgets,
        )

    async def get_savings_progress(
        self, *, user_id: UUID, currency: str
    ) -> SavingsProgressAnalyticsResponse:
        overview = await SavingsService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        return SavingsProgressAnalyticsResponse(
            currency=overview.currency,
            total_goals=overview.total_goals,
            active_goals=overview.active_goals,
            completed_goals=overview.completed_goals,
            total_target_amount=overview.total_target_amount,
            total_saved_amount=overview.total_saved_amount,
            total_remaining_amount=overview.total_remaining_amount,
            overall_progress_percentage=overview.overall_progress_percentage,
            goals=overview.goals,
        )

    async def get_investment_performance(
        self, *, user_id: UUID, currency: str
    ) -> InvestmentPerformanceAnalyticsResponse:
        inv_service = InvestmentService(self._session)
        summary = await inv_service.get_portfolio_summary(user_id=user_id, currency=currency)
        allocation = await inv_service.get_asset_allocation(user_id=user_id, currency=currency)
        return InvestmentPerformanceAnalyticsResponse(
            currency=summary.currency,
            holdings_count=summary.holdings_count,
            total_invested=summary.total_invested,
            total_current_value=summary.total_current_value,
            total_unrealized_pnl=summary.total_unrealized_pnl,
            total_realized_pnl=summary.total_realized_pnl,
            total_pnl=summary.total_pnl,
            return_percentage=summary.return_percentage,
            allocations=allocation.allocations,
        )

    async def get_loan_liabilities(
        self, *, user_id: UUID, currency: str
    ) -> LoanLiabilitiesAnalyticsResponse:
        overview = await LoanService(self._session).get_overview(user_id=user_id, currency=currency)
        active_loans = await LoanRepository(self._session).list_active_for_user(
            user_id=user_id, currency=currency
        )
        grouped: dict[str, list[Decimal]] = {}
        counts: dict[str, int] = defaultdict(int)
        for loan in active_loans:
            counts[loan.loan_type] += 1
            if loan.loan_type not in grouped:
                grouped[loan.loan_type] = [Decimal("0.00"), Decimal("0.00")]
            grouped[loan.loan_type][0] += Decimal(loan.outstanding_principal)
            grouped[loan.loan_type][1] += Decimal(loan.emi_amount)

        by_type = [
            LoanTypeLiabilityItem(
                loan_type=loan_type,
                loans_count=counts[loan_type],
                total_outstanding_principal=_quantize(vals[0]),
                monthly_emi_total=_quantize(vals[1]),
            )
            for loan_type, vals in sorted(grouped.items())
        ]
        return LoanLiabilitiesAnalyticsResponse(
            currency=overview.currency,
            active_loans_count=overview.active_loans_count,
            total_principal=overview.total_principal,
            total_outstanding_principal=overview.total_outstanding_principal,
            total_monthly_emi=overview.total_monthly_emi,
            overdue_installments_count=overview.overdue_installments_count,
            upcoming_installments_30d_amount=overview.upcoming_installments_30d_amount,
            liabilities_by_type=by_type,
        )

    async def get_recurring_expenses(
        self, *, user_id: UUID, currency: str
    ) -> RecurringExpensesAnalyticsResponse:
        return await SubscriptionService(self._session).get_overview(
            user_id=user_id, currency=currency
        )

    async def get_financial_obligations(
        self, *, user_id: UUID, currency: str
    ) -> FinancialObligationsAnalyticsResponse:
        loans = await LoanService(self._session).get_overview(user_id=user_id, currency=currency)
        subs = await SubscriptionService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        accounts = await self.get_account_breakdown(
            user_id=user_id,
            currency=currency,
            period="monthly",
            start_date=None,
            end_date=None,
        )
        total_monthly_fixed = _quantize(loans.total_monthly_emi + subs.monthly_recurring_total)
        total_upcoming_30d = _quantize(
            loans.upcoming_installments_30d_amount + subs.upcoming_30d_total
        )
        total_debt = _quantize(loans.total_outstanding_principal + accounts.credit_card_liabilities)
        return FinancialObligationsAnalyticsResponse(
            currency=currency,
            monthly_loan_emi=loans.total_monthly_emi,
            monthly_recurring_subscriptions=subs.monthly_recurring_total,
            total_monthly_fixed_obligations=total_monthly_fixed,
            upcoming_30d_loan_emis=loans.upcoming_installments_30d_amount,
            upcoming_30d_subscriptions=subs.upcoming_30d_total,
            total_upcoming_30d_obligations=total_upcoming_30d,
            overdue_loan_installments_count=loans.overdue_installments_count,
            credit_card_liabilities=accounts.credit_card_liabilities,
            total_debt_outstanding=total_debt,
        )

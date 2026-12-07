"""Financial Health Service gathering user metrics, scoring, and saving monthly snapshots."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.accounts.models import FinancialAccount
from app.modules.budgets.service import BudgetService
from app.modules.financial_health.repository import FinancialHealthRepository
from app.modules.financial_health.schemas import (
    FinancialHealthHistoryItem,
    FinancialHealthHistoryResponse,
    FinancialHealthMetricsSnapshot,
    FinancialHealthResponse,
    HealthComponentSchema,
)
from app.modules.financial_health.scoring_rules import (
    HEALTH_DISCLAIMER,
    HealthScoringConfig,
    evaluate_financial_health_components,
)
from app.modules.loans.service import LoanService
from app.modules.transactions.models import Transaction

_ZERO = Decimal("0.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class FinancialHealthService:
    """Computes transparent Financial Health Score and persists monthly trend snapshots."""

    def __init__(
        self,
        session: AsyncSession,
        config: HealthScoringConfig | None = None,
    ) -> None:
        self._session = session
        self._repo = FinancialHealthRepository(session)
        self._config = config or HealthScoringConfig()

    async def get_financial_health(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        persist_snapshot: bool = True,
    ) -> FinancialHealthResponse:
        now = datetime.now(UTC)
        month_label = now.strftime("%Y-%m")
        trailing_start = now - timedelta(days=30)

        # 1. Trailing 30-day income & expenses (excluding transfers)
        flow_stmt = (
            select(
                Transaction.transaction_type,
                func.coalesce(func.sum(Transaction.amount), _ZERO),
                func.count(Transaction.id),
            )
            .where(
                Transaction.user_id == user_id,
                Transaction.status == "posted",
                Transaction.currency == currency,
                Transaction.transaction_type.in_(["income", "expense"]),
                Transaction.transaction_date >= trailing_start,
                Transaction.transaction_date <= now,
            )
            .group_by(Transaction.transaction_type)
        )
        flow_rows = (await self._session.execute(flow_stmt)).all()
        monthly_income = _ZERO
        monthly_expenses = _ZERO
        for tx_type, total_amt, _cnt in flow_rows:
            if tx_type == "income":
                monthly_income = _q(Decimal(str(total_amt)))
            else:
                monthly_expenses = _q(Decimal(str(total_amt)))

        total_tx_stmt = select(func.count(Transaction.id)).where(
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.currency == currency,
        )
        total_posted_tx = int((await self._session.execute(total_tx_stmt)).scalar_one() or 0)

        # 2. Trailing 8-week expense buckets for consistency CV
        week_start = now - timedelta(days=56)
        exp_stmt = select(Transaction.transaction_date, Transaction.amount).where(
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.transaction_type == "expense",
            Transaction.currency == currency,
            Transaction.transaction_date >= week_start,
            Transaction.transaction_date <= now,
        )
        week_buckets: dict[str, Decimal] = defaultdict(lambda: _ZERO)
        for tx_dt, amt in (await self._session.execute(exp_stmt)).all():
            iso_yr, iso_wk, _ = _as_utc(tx_dt).isocalendar()
            week_buckets[f"{iso_yr}-W{iso_wk:02d}"] += _q(Decimal(str(amt)))

        # 3. Liquid cash balances & credit card debt
        acct_stmt = select(FinancialAccount).where(
            FinancialAccount.user_id == user_id,
            FinancialAccount.currency == currency,
            FinancialAccount.status != "closed",
        )
        liquid_cash = _ZERO
        cc_outstanding = _ZERO
        for acct in (await self._session.execute(acct_stmt)).scalars().all():
            bal = _q(Decimal(str(acct.current_balance)))
            if acct.account_type == "credit_card":
                cc_outstanding += max(_ZERO, -bal)
            else:
                liquid_cash += bal
        liquid_cash = _q(liquid_cash)
        cc_outstanding = _q(cc_outstanding)

        # 4. Loans & Budgets
        loans_ov = await LoanService(self._session).get_overview(user_id=user_id, currency=currency)
        budgets_ov = await BudgetService(self._session).get_overview(
            user_id=user_id, currency=currency
        )

        evaluated = evaluate_financial_health_components(
            monthly_income=monthly_income,
            monthly_expenses=monthly_expenses,
            liquid_cash_balance=liquid_cash,
            monthly_debt_emi=loans_ov.total_monthly_emi,
            credit_card_outstanding=cc_outstanding,
            active_budgets_count=budgets_ov.active_budgets_count,
            budget_utilization_percent=budgets_ov.overall_utilization_percent,
            exceeded_budgets_count=budgets_ov.exceeded_count,
            weekly_expense_buckets=list(week_buckets.values()),
            total_posted_transactions=total_posted_tx,
            config=self._config,
        )

        component_dtos = [
            HealthComponentSchema(
                key=c.key,
                name=c.name,
                status=c.status,
                score=c.score,
                weight=c.weight,
                raw_value=c.raw_value,
                benchmark=c.benchmark,
                explanation=c.explanation,
            )
            for c in evaluated.components
        ]
        metrics_dto = FinancialHealthMetricsSnapshot(
            monthly_income=monthly_income,
            monthly_expenses=monthly_expenses,
            liquid_cash_balance=liquid_cash,
            monthly_debt_emi=loans_ov.total_monthly_emi,
            credit_card_outstanding=cc_outstanding,
            active_budgets_count=budgets_ov.active_budgets_count,
            budget_utilization_percent=budgets_ov.overall_utilization_percent,
            total_posted_transactions=total_posted_tx,
        )

        if persist_snapshot:
            await self._repo.upsert_monthly_snapshot(
                user_id=user_id,
                currency=currency,
                snapshot_month=month_label,
                overall_score=evaluated.overall_score,
                status=evaluated.status,
                tier=evaluated.tier,
                components_json={"items": [c.model_dump(mode="json") for c in component_dtos]},
                metrics_json=metrics_dto.model_dump(mode="json"),
                computed_at=now,
            )
            await self._session.commit()

        return FinancialHealthResponse(
            currency=currency,
            snapshot_month=month_label,
            computed_at=now,
            status=evaluated.status,
            overall_score=evaluated.overall_score,
            tier=evaluated.tier,
            disclaimer=evaluated.disclaimer,
            missing_data_reasons=evaluated.missing_data_reasons,
            components=component_dtos,
            metrics=metrics_dto,
            strengths=evaluated.strengths,
            recommendations=evaluated.recommendations,
        )

    async def get_financial_health_history(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        months: int = 6,
    ) -> FinancialHealthHistoryResponse:
        rows = await self._repo.list_history(user_id=user_id, currency=currency, limit=months)
        return FinancialHealthHistoryResponse(
            currency=currency,
            months=months,
            disclaimer=HEALTH_DISCLAIMER,
            snapshots=[FinancialHealthHistoryItem.model_validate(r) for r in rows],
        )

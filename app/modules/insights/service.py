"""Rule-based Financial Insights Engine generating evidence-backed observations."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.schemas import DateRangeWindow
from app.modules.analytics.service import resolve_date_window
from app.modules.analytics.spending import SpendingIntelligenceService
from app.modules.budgets.service import BudgetService
from app.modules.insights.exceptions import InsightNotFoundError
from app.modules.insights.repository import InsightRepository
from app.modules.insights.schemas import InsightResponse
from app.modules.investments.repository import InvestmentRepository
from app.modules.investments.service import compute_investment_metrics
from app.modules.loans.models import Loan, LoanInstallment
from app.modules.savings.service import SavingsService
from app.modules.subscriptions.service import SubscriptionService

_ZERO = Decimal("0.00")


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class FinancialInsightsService:
    """Evaluates deterministic rules over real user records and avoids duplicate insights."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = InsightRepository(session)

    async def generate_insights_for_user(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> int:
        """Evaluate all deterministic rules and insert unseen insights idempotently."""
        now = datetime.now(UTC)
        period_label = now.strftime("%Y-%m")
        window: DateRangeWindow = resolve_date_window(
            period="monthly", start_date=None, end_date=now
        )
        created_count = 0

        # 1. Category spending increase vs previous period (>= +25% & >= 100 delta)
        cat_resp = await SpendingIntelligenceService(self._session).get_spending_categories(
            user_id=user_id, currency=currency, window=window
        )
        for item in cat_resp.items:
            if (
                item.previous_period_amount > _ZERO
                and item.delta_percent is not None
                and item.delta_percent >= Decimal("25.00")
                and item.delta_amount >= Decimal("100.00")
            ):
                key_slug = item.category_name.lower().replace(" ", "_")[:40]
                _, inserted = await self._repo.create_idempotent(
                    user_id=user_id,
                    insight_type="category_spending_increase",
                    severity="warning",
                    title=f"{item.category_name} spending increased",
                    description=(
                        f"You spent {item.total_amount} {currency} on {item.category_name} "
                        f"this period, up {item.delta_percent}% from "
                        f"{item.previous_period_amount} {currency}."
                    ),
                    supporting_metrics={
                        "category": item.category_name,
                        "current_amount": str(item.total_amount),
                        "previous_amount": str(item.previous_period_amount),
                        "delta_amount": str(item.delta_amount),
                        "delta_percent": str(item.delta_percent),
                        "currency": currency,
                    },
                    period_label=period_label,
                    period_start=window.start_date,
                    period_end=window.end_date,
                    dedupe_key=f"cat_inc:{currency}:{key_slug}:{period_label}",
                )
                if inserted:
                    created_count += 1

        # 2. Budgets approaching threshold or exceeded
        budgets_ov = await BudgetService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        for b in budgets_ov.budgets:
            if b.is_exceeded or b.is_threshold_breached:
                kind = "budget_exceeded" if b.is_exceeded else "budget_threshold_approaching"
                sev = "critical" if b.is_exceeded else "warning"
                title = (
                    f"Budget exceeded: {b.name}"
                    if b.is_exceeded
                    else f"Budget approaching limit: {b.name}"
                )
                _, inserted = await self._repo.create_idempotent(
                    user_id=user_id,
                    insight_type=kind,
                    severity=sev,
                    title=title,
                    description=(
                        f"Budget '{b.name}' is at {b.spending_percentage}% utilization "
                        f"({b.spent_amount} of {b.total_amount} {currency})."
                    ),
                    supporting_metrics={
                        "budget_id": str(b.id),
                        "budget_name": b.name,
                        "spent_amount": str(b.spent_amount),
                        "total_amount": str(b.total_amount),
                        "spending_percentage": str(b.spending_percentage),
                        "currency": currency,
                    },
                    period_label=period_label,
                    period_start=_as_utc(b.start_date),
                    period_end=_as_utc(b.end_date),
                    dedupe_key=f"{kind}:{b.id}:{period_label}",
                )
                if inserted:
                    created_count += 1

        # 3. Recurring expenses check
        subs_ov = await SubscriptionService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        if subs_ov.active_count > 0 and subs_ov.monthly_recurring_total > _ZERO:
            _, inserted = await self._repo.create_idempotent(
                user_id=user_id,
                insight_type="recurring_expenses_summary",
                severity="info",
                title="Active recurring obligations overview",
                description=(
                    f"You have {subs_ov.active_count} active subscription(s) totaling "
                    f"{subs_ov.monthly_recurring_total} {currency}/month "
                    f"({subs_ov.yearly_recurring_total} {currency}/year)."
                ),
                supporting_metrics={
                    "active_count": subs_ov.active_count,
                    "monthly_recurring_total": str(subs_ov.monthly_recurring_total),
                    "yearly_recurring_total": str(subs_ov.yearly_recurring_total),
                    "currency": currency,
                },
                period_label=period_label,
                period_start=window.start_date,
                period_end=window.end_date,
                dedupe_key=f"recurring:{currency}:{period_label}",
            )
            if inserted:
                created_count += 1

        # 4. Savings goal pace check
        savings_ov = await SavingsService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        for goal in savings_ov.goals:
            if goal.status == "active" and not goal.is_completed:
                progress = await SavingsService(self._session).get_progress(
                    user_id=user_id, goal_id=goal.id
                )
                if (
                    progress.required_monthly_contribution > progress.average_monthly_pace
                    and progress.required_monthly_contribution > _ZERO
                ):
                    _, inserted = await self._repo.create_idempotent(
                        user_id=user_id,
                        insight_type="savings_pace_below_target",
                        severity="warning",
                        title=f"Savings behind target pace: {goal.name}",
                        description=(
                            f"Goal '{goal.name}' requires {progress.required_monthly_contribution} "
                            f"{currency}/month vs current average pace of "
                            f"{progress.average_monthly_pace} {currency}/month."
                        ),
                        supporting_metrics={
                            "goal_id": str(goal.id),
                            "required_monthly": str(progress.required_monthly_contribution),
                            "average_monthly_pace": str(progress.average_monthly_pace),
                            "remaining_amount": str(goal.remaining_amount),
                            "currency": currency,
                        },
                        period_label=period_label,
                        period_start=window.start_date,
                        period_end=_as_utc(goal.target_date),
                        dedupe_key=f"savings_lag:{goal.id}:{period_label}",
                    )
                    if inserted:
                        created_count += 1

        # 5. Upcoming or overdue loan installments within 7 days
        horizon = now + timedelta(days=7)
        loan_stmt = (
            select(LoanInstallment, Loan)
            .join(Loan, Loan.id == LoanInstallment.loan_id)
            .where(
                Loan.user_id == user_id,
                Loan.currency == currency,
                Loan.status == "active",
                LoanInstallment.status.in_(("pending", "partial", "overdue")),
                LoanInstallment.due_date <= horizon,
            )
        )
        for inst, loan in (await self._session.execute(loan_stmt)).all():
            due_dt = _as_utc(inst.due_date)
            rem = max(_ZERO, Decimal(str(inst.total_amount)) - Decimal(str(inst.paid_amount)))
            if rem <= _ZERO:
                continue
            is_overdue = due_dt < now or inst.status == "overdue"
            sev = "critical" if is_overdue else "warning"
            loan_tag = "overdue" if is_overdue else "upcoming"
            _, inserted = await self._repo.create_idempotent(
                user_id=user_id,
                insight_type="loan_payment_attention",
                severity=sev,
                title=(
                    f"Overdue loan EMI: {loan.name}"
                    if is_overdue
                    else f"Upcoming loan EMI due: {loan.name}"
                ),
                description=(
                    f"Installment #{inst.installment_number} of {rem} {currency} "
                    f"for '{loan.name}' is due on {due_dt.date().isoformat()}."
                ),
                supporting_metrics={
                    "loan_id": str(loan.id),
                    "installment_id": str(inst.id),
                    "amount_due": str(rem),
                    "due_date": due_dt.isoformat(),
                    "is_overdue": is_overdue,
                    "currency": currency,
                },
                period_label=period_label,
                period_start=window.start_date,
                period_end=due_dt,
                dedupe_key=f"loan_due:{loan.id}:{inst.id}:{loan_tag}",
            )
            if inserted:
                created_count += 1

        # 6. Significant investment valuation changes (>= 10% gain or loss)
        holdings = await InvestmentRepository(self._session).list_active_for_user(
            user_id=user_id, currency=currency
        )
        for inv in holdings:
            m = compute_investment_metrics(inv)
            pct = m["unrealized_pnl_pct"]
            if abs(pct) >= Decimal("10.00"):
                sev = "positive" if pct > _ZERO else "warning"
                direction = "gained" if pct > _ZERO else "declined"
                _, inserted = await self._repo.create_idempotent(
                    user_id=user_id,
                    insight_type="investment_valuation_change",
                    severity=sev,
                    title=f"Investment {direction}: {inv.name}",
                    description=(
                        f"'{inv.name}' has {direction} {abs(pct)}% "
                        f"(unrealized P&L: {m['unrealized_pnl']} {currency})."
                    ),
                    supporting_metrics={
                        "investment_id": str(inv.id),
                        "invested_amount": str(inv.invested_amount),
                        "current_value": str(inv.current_value),
                        "unrealized_pnl": str(m["unrealized_pnl"]),
                        "unrealized_pnl_pct": str(pct),
                        "currency": currency,
                    },
                    period_label=period_label,
                    period_start=window.start_date,
                    period_end=window.end_date,
                    dedupe_key=f"inv_change:{inv.id}:{period_label}",
                )
                if inserted:
                    created_count += 1

        await self._session.commit()
        return created_count

    async def list_insights(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        status: str | None = None,
        insight_type: str | None = None,
        refresh: bool = True,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[InsightResponse], int]:
        if refresh:
            await self.generate_insights_for_user(user_id=user_id, currency=currency)
        rows, total = await self._repo.list_for_user(
            user_id=user_id,
            status=status,
            insight_type=insight_type,
            page=page,
            page_size=page_size,
        )
        return [InsightResponse.model_validate(row) for row in rows], total

    async def get_insight(self, *, user_id: UUID, insight_id: UUID) -> InsightResponse:
        row = await self._repo.get_by_id_for_user(insight_id=insight_id, user_id=user_id)
        if row is None:
            raise InsightNotFoundError(message="Financial insight not found.")
        return InsightResponse.model_validate(row)

    async def mark_read(self, *, user_id: UUID, insight_id: UUID) -> InsightResponse:
        row = await self._repo.get_by_id_for_user(insight_id=insight_id, user_id=user_id)
        if row is None:
            raise InsightNotFoundError(message="Financial insight not found.")
        if row.status == "unread":
            row.status = "read"
            row.read_at = datetime.now(UTC)
            await self._session.commit()
            await self._session.refresh(row)
        return InsightResponse.model_validate(row)

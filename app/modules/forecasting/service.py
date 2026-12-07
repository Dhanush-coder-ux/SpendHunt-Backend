"""Deterministic Forecasting Service using historical flows and recurring obligations."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.analytics.cashflow import CashFlowIntelligenceService
from app.modules.categories.models import TransactionCategory
from app.modules.forecasting.methods import (
    confidence_band,
    exponential_smoothing,
    simple_moving_average,
)
from app.modules.forecasting.schemas import (
    CategoryExpenseForecastItem,
    ConfidenceLiteral,
    ExpenseForecastResponse,
    FinancialForecastResponse,
    ForecastMethodLiteral,
    ForecastPoint,
    ForecastStatusLiteral,
    SavingsForecastResponse,
    SavingsGoalForecastItem,
    ScenarioSimulationRequest,
    ScenarioSimulationResponse,
)
from app.modules.loans.service import LoanService
from app.modules.savings.repository import SavingsRepository
from app.modules.subscriptions.service import SubscriptionService
from app.modules.transactions.models import Transaction

_ZERO = Decimal("0.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def _shift_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + delta
    return total // 12, (total % 12) + 1


def _resolve_confidence(observed_months: int) -> tuple[ForecastStatusLiteral, ConfidenceLiteral]:
    if observed_months <= 0:
        return "insufficient_data", "none"
    if observed_months < 3:
        return "computed", "low"
    if observed_months < 6:
        return "computed", "medium"
    return "computed", "high"


class ForecastingService:
    """Produces transparent statistical forecasts without inventing missing history."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _scheduled_monthly_obligations(self, *, user_id: UUID, currency: str) -> Decimal:
        loans_ov = await LoanService(self._session).get_overview(user_id=user_id, currency=currency)
        subs_ov = await SubscriptionService(self._session).get_overview(
            user_id=user_id, currency=currency
        )
        return _q(loans_ov.total_monthly_emi + subs_ov.monthly_recurring_total)

    async def get_financial_forecast(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        months_ahead: int = 3,
        method: ForecastMethodLiteral = "exponential_smoothing",
        history_months: int = 6,
    ) -> FinancialForecastResponse:
        now = datetime.now(UTC)
        history = await CashFlowIntelligenceService(self._session).get_cashflow_history(
            user_id=user_id, currency=currency, months=history_months
        )
        active_months = [pt for pt in history.series if pt.income > _ZERO or pt.expenses > _ZERO]
        observed_count = len(active_months)
        status, confidence = _resolve_confidence(observed_count)
        obligations_monthly = await self._scheduled_monthly_obligations(
            user_id=user_id, currency=currency
        )

        incomes = [pt.income for pt in active_months]
        expenses = [pt.expenses for pt in active_months]

        if status == "insufficient_data":
            proj_income = _ZERO
            # Never fabricate discretionary expenses; show known recurring baseline only.
            proj_expense = obligations_monthly
            proj_savings = _q(proj_income - proj_expense)
            assumptions = [
                "No historical income or expense observations found in lookback window.",
                (
                    f"Projected outflow reflects scheduled recurring obligations "
                    f"({obligations_monthly} {currency}/mo) only."
                ),
            ]
        else:
            if method == "simple_moving_average":
                proj_income = simple_moving_average(incomes, window=3)
                base_expense = simple_moving_average(expenses, window=3)
            else:
                proj_income = exponential_smoothing(incomes)
                base_expense = exponential_smoothing(expenses)

            # Ensure projected monthly expenses never fall below known fixed recurring obligations
            proj_expense = max(base_expense, obligations_monthly)
            proj_savings = _q(proj_income - proj_expense)
            assumptions = [
                f"Method: {method.replace('_', ' ')} over {observed_count} active month(s).",
                (
                    f"Known recurring EMI + subscription baseline: "
                    f"{obligations_monthly} {currency}/month."
                ),
                "Internal inter-account transfers are excluded from income and expense baselines.",
            ]

        series: list[ForecastPoint] = [
            ForecastPoint(
                month=pt.month,
                data_type="actual",
                income=pt.income,
                expenses=pt.expenses,
                net_cash_flow=pt.net_cash_flow,
                expected_savings=pt.net_savings,
                recurring_obligations=obligations_monthly,
            )
            for pt in history.series
        ]

        for step in range(1, months_ahead + 1):
            yr, mo = _shift_months(now.year, now.month, step)
            lower_e, upper_e = confidence_band(
                point_estimate=proj_expense,
                historical_values=expenses,
                step_ahead=step,
            )
            series.append(
                ForecastPoint(
                    month=f"{yr:04d}-{mo:02d}",
                    data_type="forecasted",
                    income=proj_income,
                    expenses=proj_expense,
                    net_cash_flow=proj_savings,
                    expected_savings=proj_savings,
                    recurring_obligations=obligations_monthly,
                    expense_lower_bound=lower_e,
                    expense_upper_bound=upper_e,
                )
            )

        return FinancialForecastResponse(
            currency=currency,
            method=method,
            status=status,
            confidence=confidence,
            observations_months=observed_count,
            months_ahead=months_ahead,
            projected_monthly_income=proj_income,
            projected_monthly_expenses=proj_expense,
            projected_monthly_savings=proj_savings,
            upcoming_recurring_obligations_monthly=obligations_monthly,
            series=series,
            assumptions=assumptions,
        )

    async def get_expense_forecast(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        months_ahead: int = 3,
        method: ForecastMethodLiteral = "exponential_smoothing",
    ) -> ExpenseForecastResponse:
        full = await self.get_financial_forecast(
            user_id=user_id,
            currency=currency,
            months_ahead=months_ahead,
            method=method,
        )
        now = datetime.now(UTC)
        lookback_start = now - timedelta(days=90)
        stmt = (
            select(
                Transaction.category_id,
                TransactionCategory.name,
                Transaction.transaction_date,
                Transaction.amount,
            )
            .outerjoin(TransactionCategory, Transaction.category_id == TransactionCategory.id)
            .where(
                Transaction.user_id == user_id,
                Transaction.status == "posted",
                Transaction.transaction_type == "expense",
                Transaction.currency == currency,
                Transaction.transaction_date >= lookback_start,
                Transaction.transaction_date <= now,
            )
        )
        rows = (await self._session.execute(stmt)).all()
        cat_monthly: dict[tuple[UUID | None, str], dict[str, Decimal]] = defaultdict(
            lambda: defaultdict(lambda: _ZERO)
        )
        distinct_months: set[str] = set()
        for cat_id, cat_name, tx_dt, amt in rows:
            m_label = tx_dt.strftime("%Y-%m")
            distinct_months.add(m_label)
            key = (cat_id, str(cat_name or "Uncategorized"))
            cat_monthly[key][m_label] += _q(Decimal(str(amt)))

        sorted_months = sorted(distinct_months)
        cat_forecasts: list[CategoryExpenseForecastItem] = []
        if sorted_months:
            for (cat_id, cat_name), month_map in cat_monthly.items():
                vals = [month_map[m] for m in sorted_months]
                avg = _q(sum(vals, _ZERO) / Decimal(len(vals)))
                proj = (
                    simple_moving_average(vals, window=3)
                    if method == "simple_moving_average"
                    else exponential_smoothing(vals)
                )
                cat_forecasts.append(
                    CategoryExpenseForecastItem(
                        category_id=cat_id,
                        category_name=cat_name,
                        projected_monthly_spend=proj,
                        trailing_average_spend=avg,
                    )
                )
        cat_forecasts.sort(key=lambda c: c.projected_monthly_spend, reverse=True)

        forecast_pts = [pt for pt in full.series if pt.data_type == "forecasted"]
        first_pt = forecast_pts[0] if forecast_pts else None

        return ExpenseForecastResponse(
            currency=currency,
            method=method,
            status=full.status,
            confidence=full.confidence,
            observations_months=full.observations_months,
            projected_monthly_expenses=full.projected_monthly_expenses,
            expense_lower_bound=first_pt.expense_lower_bound or _ZERO if first_pt else _ZERO,
            expense_upper_bound=first_pt.expense_upper_bound or _ZERO if first_pt else _ZERO,
            scheduled_obligations_monthly=full.upcoming_recurring_obligations_monthly,
            category_forecasts=cat_forecasts[:10],
            series=full.series,
            assumptions=full.assumptions,
        )

    async def get_savings_forecast(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> SavingsForecastResponse:
        now = datetime.now(UTC)
        full = await self.get_financial_forecast(
            user_id=user_id,
            currency=currency,
            months_ahead=3,
            method="exponential_smoothing",
        )
        surplus = max(_ZERO, full.projected_monthly_savings)
        goals = await SavingsRepository(self._session).list_all_for_overview(
            user_id=user_id, currency=currency
        )

        goal_items: list[SavingsGoalForecastItem] = []
        for goal in goals:
            target = _q(Decimal(str(goal.target_amount)))
            curr = _q(Decimal(str(goal.current_amount)))
            rem = max(_ZERO, _q(target - curr))
            target_dt = (
                goal.target_date.replace(tzinfo=UTC)
                if goal.target_date.tzinfo is None
                else goal.target_date.astimezone(UTC)
            )
            if rem == _ZERO:
                est_months: int | None = 0
                proj_dt: datetime | None = now
                on_track: bool | None = True
            elif surplus > _ZERO:
                est_months = int((rem / surplus).to_integral_value(rounding="ROUND_CEILING"))
                yr, mo = _shift_months(now.year, now.month, est_months)
                proj_dt = datetime(yr, mo, min(28, now.day), tzinfo=UTC)
                on_track = proj_dt <= target_dt
            else:
                est_months = None
                proj_dt = None
                on_track = False

            goal_items.append(
                SavingsGoalForecastItem(
                    goal_id=goal.id,
                    name=goal.name,
                    target_amount=target,
                    current_amount=curr,
                    remaining_amount=rem,
                    target_date=target_dt,
                    projected_monthly_surplus_available=surplus,
                    estimated_months_to_complete=est_months,
                    projected_completion_date=proj_dt,
                    on_track_for_target_date=on_track,
                )
            )

        return SavingsForecastResponse(
            currency=currency,
            status=full.status,
            confidence=full.confidence,
            projected_monthly_savings_capacity=surplus,
            goals=goal_items,
            assumptions=full.assumptions
            + ["Goal ETAs assume 100% of projected monthly surplus is allocated to the goal."],
        )

    async def simulate_scenario(
        self,
        *,
        user_id: UUID,
        payload: ScenarioSimulationRequest,
    ) -> ScenarioSimulationResponse:
        exp_forecast = await self.get_expense_forecast(
            user_id=user_id,
            currency=payload.currency,
            months_ahead=payload.months_ahead,
            method=payload.method,
        )
        full = await self.get_financial_forecast(
            user_id=user_id,
            currency=payload.currency,
            months_ahead=payload.months_ahead,
            method=payload.method,
        )

        base_inc = full.projected_monthly_income
        base_exp = full.projected_monthly_expenses
        base_sav = full.projected_monthly_savings

        # Apply percentage cut across general expenses or targeted categories
        cut_savings = _ZERO
        if payload.category_cuts:
            cat_map = {
                c.category_name.lower(): c.projected_monthly_spend
                for c in exp_forecast.category_forecasts
            }
            for cut in payload.category_cuts:
                cat_spend = cat_map.get(cut.category_name.strip().lower(), _ZERO)
                cut_savings += _q(cat_spend * (cut.reduction_percent / Decimal("100.00")))

        general_cut = _q(base_exp * (payload.expense_reduction_percent / Decimal("100.00")))
        total_expense_cut = min(base_exp, _q(general_cut + cut_savings))

        sim_inc = _q(base_inc + payload.extra_monthly_income)
        sim_exp = _q(max(_ZERO, base_exp - total_expense_cut) + payload.extra_monthly_debt_payment)
        sim_sav = _q(sim_inc - sim_exp)

        monthly_gain = _q(sim_sav - base_sav)
        horizon = Decimal(payload.months_ahead)
        cum_base = _q(base_sav * horizon)
        cum_sim = _q(sim_sav * horizon)

        return ScenarioSimulationResponse(
            currency=payload.currency,
            months_ahead=payload.months_ahead,
            baseline_monthly_income=base_inc,
            baseline_monthly_expenses=base_exp,
            baseline_monthly_savings=base_sav,
            simulated_monthly_income=sim_inc,
            simulated_monthly_expenses=sim_exp,
            simulated_monthly_savings=sim_sav,
            monthly_savings_gain=monthly_gain,
            cumulative_savings_over_horizon=cum_sim,
            baseline_cumulative_savings=cum_base,
            assumptions=[
                f"Baseline derived via {payload.method.replace('_', ' ')}.",
                f"Applied {payload.expense_reduction_percent}% general expense reduction and "
                f"{len(payload.category_cuts)} targeted category cut(s).",
                f"Added {payload.extra_monthly_income} {payload.currency}/mo income and "
                f"{payload.extra_monthly_debt_payment} {payload.currency}/mo extra debt service.",
            ],
        )

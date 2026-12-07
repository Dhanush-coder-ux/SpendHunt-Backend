"""Deterministic Financial Intelligence Engine composing M3-M5 services via Decimal."""

from datetime import UTC, date, datetime
from decimal import ROUND_CEILING, Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.analytics.cashflow import CashFlowIntelligenceService
from app.modules.analytics.service import resolve_date_window
from app.modules.analytics.spending import SpendingIntelligenceService
from app.modules.financial_health.repository import FinancialHealthRepository
from app.modules.intelligence.facade import FinancialIntelligenceFacade
from app.modules.loans.emi_calculator import simulate_prepayment
from app.modules.loans.schemas import LoanResponse
from app.modules.loans.service import LoanService
from app.modules.recommendations.schemas import (
    DebtStrategySummary,
    EmergencyFundSummary,
    FinancialIntelligenceBundle,
    GoalTrajectoryItem,
    SavingsOptimizationSummary,
    SpendingBehaviorSummary,
)
from app.modules.savings.service import SavingsService, compute_goal_metrics

_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def _add_months_date(base: date, months: int) -> date:
    total = (base.year * 12 + (base.month - 1)) + max(0, months)
    yr, mo = total // 12, (total % 12) + 1
    day = min(base.day, 28)
    return date(yr, mo, day)


class DeterministicIntelligenceEngine:
    """Computes spending, savings, emergency fund, debt & goal intelligence strictly in Decimal."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._facade = FinancialIntelligenceFacade(session)
        self._spending_svc = SpendingIntelligenceService(session)
        self._cashflow_svc = CashFlowIntelligenceService(session)
        self._loan_svc = LoanService(session)
        self._savings_svc = SavingsService(session)
        self._health_repo = FinancialHealthRepository(session)

    async def build_bundle(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        emergency_fund_target_months: int = 6,
        target_savings_rate_percent: Decimal = Decimal("20.00"),
    ) -> FinancialIntelligenceBundle:
        """Assemble unified deterministic intelligence bundle reusing M3-M5 services."""
        overview = await self._facade.get_financial_overview(
            user_id=user_id, currency=currency, period="monthly"
        )
        health = await self._facade.get_financial_health(user_id=user_id, currency=currency)
        snaps = await self._health_repo.list_history(user_id=user_id, currency=currency, limit=1)
        latest_snap = snaps[-1] if snaps else None

        window = resolve_date_window(period="monthly", start_date=None, end_date=None)
        spend_ov = await self._spending_svc.get_spending_overview(
            user_id=user_id, currency=currency, window=window
        )
        anomalies = await self._spending_svc.detect_spending_anomalies(
            user_id=user_id, currency=currency, window=window
        )
        cf_history = await self._cashflow_svc.get_cashflow_history(
            user_id=user_id, currency=currency, months=6
        )

        active_months = [pt for pt in cf_history.series if pt.income > _ZERO or pt.expenses > _ZERO]
        months_observed = len(active_months)
        min_data_met = months_observed >= 2 or spend_ov.transaction_count >= 5

        monthly_spend = _q(overview.total_expenses)
        monthly_income = _q(overview.total_income)
        weekly_avg = _q(monthly_spend / Decimal("4.33")) if monthly_spend > _ZERO else _ZERO
        exp_income_ratio = _q(monthly_spend / monthly_income) if monthly_income > _ZERO else _ZERO

        # Flag unusual categories only with baseline history to avoid false positives
        unusual_cats: list[dict[str, object]] = []
        for cat in spend_ov.top_categories:
            prev = cat.previous_period_amount
            curr = cat.total_amount
            if (
                prev >= Decimal("500.00")
                and cat.delta_percent is not None
                and cat.delta_percent >= Decimal("25.00")
                and cat.transaction_count >= 2
            ):
                unusual_cats.append(
                    {
                        "category_name": cat.category_name,
                        "current_amount": str(curr),
                        "previous_amount": str(prev),
                        "delta_percent": str(cat.delta_percent),
                        "reason": (
                            f"{cat.category_name} spend rose {cat.delta_percent}% "
                            f"from {prev} to {curr} across {cat.transaction_count} transactions."
                        ),
                    }
                )
        for anom in anomalies.anomalies[:3]:
            if not any(u["category_name"] == anom.category_name for u in unusual_cats):
                unusual_cats.append(
                    {
                        "category_name": anom.category_name,
                        "current_amount": str(anom.amount),
                        "baseline_average": str(anom.baseline_average),
                        "severity": anom.severity,
                        "reason": anom.explanation,
                    }
                )

        spending_summary = SpendingBehaviorSummary(
            currency=currency,
            daily_average_spend=_q(spend_ov.daily_average),
            weekly_average_spend=weekly_avg,
            monthly_total_spend=monthly_spend,
            monthly_income=monthly_income,
            expense_to_income_ratio=exp_income_ratio,
            mom_spend_delta_percent=spend_ov.period_change_percent,
            recurring_obligations_monthly=_q(overview.recurring_obligations_monthly),
            top_categories=[
                {
                    "category_name": c.category_name,
                    "amount": str(c.total_amount),
                    "share_percent": str(c.share_percent),
                    "transaction_count": c.transaction_count,
                }
                for c in spend_ov.top_categories[:5]
            ],
            unusual_categories=unusual_cats,
            data_months_observed=months_observed,
            minimum_data_met=min_data_met,
        )

        # Savings capacity & safe reduction headroom (never exceed verified capacity)
        current_savings = _q(max(_ZERO, monthly_income - monthly_spend))
        current_rate = _q(overview.savings_rate_percent)
        target_rate = _q(target_savings_rate_percent)
        target_savings_amt = (
            _q(monthly_income * (target_rate / _HUNDRED)) if monthly_income > _ZERO else _ZERO
        )
        savings_gap = _q(max(_ZERO, target_savings_amt - current_savings))

        # Identify discretionary reduction candidates capped conservatively at 15% per top category
        potential_cuts: list[dict[str, object]] = []
        reducible_total = _ZERO
        for cat in spend_ov.top_categories[:3]:
            if cat.total_amount >= Decimal("500.00"):
                cut_amt = _q(cat.total_amount * Decimal("0.15"))
                reducible_total += cut_amt
                potential_cuts.append(
                    {
                        "category_name": cat.category_name,
                        "current_spend": str(cat.total_amount),
                        "suggested_15pct_reduction": str(cut_amt),
                    }
                )
        max_feasible = _q(current_savings + reducible_total)
        if monthly_income > _ZERO:
            max_feasible = min(monthly_income, max_feasible)

        savings_notes: list[str] = []
        if monthly_income <= _ZERO:
            savings_notes.append(
                "No verified income recorded this period; savings capacity cannot be increased "
                "until income entries are tracked."
            )
        elif savings_gap > max_feasible:
            savings_notes.append(
                "Target savings exceeds current verified cashflow plus feasible 15% spending cuts."
            )

        savings_summary = SavingsOptimizationSummary(
            currency=currency,
            monthly_income=monthly_income,
            monthly_expenses=monthly_spend,
            current_monthly_savings=current_savings,
            current_savings_rate_percent=current_rate,
            target_savings_rate_percent=target_rate,
            monthly_savings_gap=min(savings_gap, max_feasible) if monthly_income > _ZERO else _ZERO,
            max_feasible_monthly_savings=max_feasible,
            potential_expense_reductions=potential_cuts,
            notes=savings_notes,
        )

        # Emergency fund: strictly use liquid cash & bank balance, excluding volatile investments
        liquid_cash = _q(max(_ZERO, overview.total_cash_and_bank_balance))
        essential_baseline = _q(
            max(overview.recurring_obligations_monthly, monthly_spend * Decimal("0.70"))
        )
        required_ef = _q(essential_baseline * Decimal(emergency_fund_target_months))
        shortfall_ef = _q(max(_ZERO, required_ef - liquid_cash))
        coverage_pct = (
            min(_HUNDRED, _q((liquid_cash / required_ef) * _HUNDRED))
            if required_ef > _ZERO
            else _HUNDRED
        )
        months_covered = (
            _q(liquid_cash / essential_baseline) if essential_baseline > _ZERO else _ZERO
        )
        rec_ef_contrib = _q(min(current_savings * Decimal("0.50"), shortfall_ef))
        if rec_ef_contrib <= _ZERO and max_feasible > _ZERO and shortfall_ef > _ZERO:
            rec_ef_contrib = _q(min(reducible_total, shortfall_ef))

        est_ef_months: int | None = None
        est_ef_date: date | None = None
        if shortfall_ef == _ZERO:
            est_ef_months = 0
            est_ef_date = datetime.now(UTC).date()
        elif rec_ef_contrib > _ZERO:
            est_ef_months = int(
                (shortfall_ef / rec_ef_contrib).to_integral_value(rounding=ROUND_CEILING)
            )
            est_ef_date = _add_months_date(datetime.now(UTC).date(), est_ef_months)

        ef_notes = [
            "Only liquid cash, savings, current, and digital wallet balances are counted toward "
            "the emergency reserve; volatile market investments are tracked separately."
        ]
        if essential_baseline <= _ZERO:
            ef_notes.append(
                "Essential monthly baseline is 0.00 because no expenses or obligations are active."
            )

        ef_summary = EmergencyFundSummary(
            currency=currency,
            target_months=emergency_fund_target_months,
            liquid_emergency_balance=liquid_cash,
            investment_holdings_excluded=_q(overview.investment_value),
            monthly_essential_expenses=essential_baseline,
            required_emergency_fund=required_ef,
            shortfall_amount=shortfall_ef,
            coverage_percentage=coverage_pct,
            months_covered=months_covered,
            recommended_monthly_contribution=rec_ef_contrib,
            estimated_months_to_target=est_ef_months,
            estimated_completion_date=est_ef_date,
            notes=ef_notes,
        )

        # Debt intelligence: Avalanche vs Snowball using M4 simulate_prepayment
        debt_summary = await self._analyze_debt(
            user_id=user_id,
            currency=currency,
            monthly_income=monthly_income,
            credit_card_liabilities=_q(overview.credit_card_liabilities),
            available_extra_capacity=_q(current_savings * Decimal("0.40")),
        )

        # Savings Goal predictions across realistic / optimistic / conservative paces
        goals_list = await self._analyze_goals(
            user_id=user_id,
            currency=currency,
            current_monthly_savings=current_savings,
            reducible_headroom=reducible_total,
        )

        # Data quality score based on transaction count, accounts, and observed months
        tx_score = min(Decimal("0.40"), Decimal(spend_ov.transaction_count) / Decimal("25"))
        hist_score = min(Decimal("0.35"), Decimal(months_observed) * Decimal("0.10"))
        acct_score = Decimal("0.25") if overview.active_accounts_count > 0 else _ZERO
        dq_score = min(Decimal("1.0000"), tx_score + hist_score + acct_score).quantize(
            Decimal("0.0001")
        )

        return FinancialIntelligenceBundle(
            currency=currency,
            health_score=health.overall_score,
            health_tier=health.tier,
            spending=spending_summary,
            savings=savings_summary,
            emergency_fund=ef_summary,
            debt=debt_summary,
            goals=goals_list,
            snapshot_id=latest_snap.id if latest_snap else None,
            data_quality_score=dq_score,
        )

    async def _analyze_debt(
        self,
        *,
        user_id: UUID,
        currency: str,
        monthly_income: Decimal,
        credit_card_liabilities: Decimal,
        available_extra_capacity: Decimal,
    ) -> DebtStrategySummary:
        loans_ov = await self._loan_svc.get_overview(user_id=user_id, currency=currency)
        loans_list, _ = await self._loan_svc.list_loans(
            user_id=user_id, status="active", currency=currency, page=1, page_size=50
        )

        total_emi = _q(loans_ov.total_monthly_emi)
        dti_pct = _q((total_emi / monthly_income) * _HUNDRED) if monthly_income > _ZERO else _ZERO

        avalanche_info: dict[str, object] = {}
        snowball_info: dict[str, object] = {}
        extra_budget = max(_ZERO, min(available_extra_capacity, Decimal("25000.00")))

        active_loans: list[LoanResponse] = [
            ln for ln in loans_list if ln.outstanding_principal > _ZERO
        ]
        if active_loans:
            highest_rate = max(active_loans, key=lambda ln: ln.annual_interest_rate)
            smallest_bal = min(active_loans, key=lambda ln: ln.outstanding_principal)
            if extra_budget > _ZERO:
                av_sim = simulate_prepayment(
                    principal_amount=highest_rate.outstanding_principal,
                    annual_interest_rate=highest_rate.annual_interest_rate,
                    tenure_months=highest_rate.tenure_months,
                    extra_monthly_payment=extra_budget,
                )
                sb_sim = simulate_prepayment(
                    principal_amount=smallest_bal.outstanding_principal,
                    annual_interest_rate=smallest_bal.annual_interest_rate,
                    tenure_months=smallest_bal.tenure_months,
                    extra_monthly_payment=extra_budget,
                )
                avalanche_info = {
                    "strategy": "debt_avalanche",
                    "target_loan_id": str(highest_rate.id),
                    "target_loan_name": highest_rate.name,
                    "annual_interest_rate": str(highest_rate.annual_interest_rate),
                    "extra_monthly_payment": str(extra_budget),
                    "interest_saved": str(av_sim.interest_saved),
                    "months_saved": av_sim.months_saved,
                }
                snowball_info = {
                    "strategy": "debt_snowball",
                    "target_loan_id": str(smallest_bal.id),
                    "target_loan_name": smallest_bal.name,
                    "outstanding_principal": str(smallest_bal.outstanding_principal),
                    "extra_monthly_payment": str(extra_budget),
                    "interest_saved": str(sb_sim.interest_saved),
                    "months_saved": sb_sim.months_saved,
                }

        refinancing_note = (
            "Refinancing not evaluated: missing active loans with verified interest rates."
            if not active_loans
            else (
                "Verified loan rates recorded; compare foreclosure fees and APR carefully before "
                "considering balance transfer or refinancing."
                if any(ln.annual_interest_rate >= Decimal("12.00") for ln in active_loans)
                else (
                    "Existing loan interest rates are within moderate ranges; prioritize "
                    "prepayment over refinancing fees."
                )
            )
        )

        return DebtStrategySummary(
            currency=currency,
            active_loans_count=loans_ov.active_loans_count,
            total_outstanding_principal=_q(loans_ov.total_outstanding_principal),
            credit_card_liabilities=credit_card_liabilities,
            total_monthly_emi=total_emi,
            debt_to_income_percent=dti_pct,
            loans_snapshot=[
                {
                    "loan_id": str(ln.id),
                    "name": ln.name,
                    "outstanding_principal": str(ln.outstanding_principal),
                    "annual_interest_rate": str(ln.annual_interest_rate),
                    "emi_amount": str(ln.emi_amount),
                }
                for ln in active_loans[:10]
            ],
            avalanche_comparison=avalanche_info,
            snowball_comparison=snowball_info,
            refinancing_assessment=refinancing_note,
        )

    async def _analyze_goals(
        self,
        *,
        user_id: UUID,
        currency: str,
        current_monthly_savings: Decimal,
        reducible_headroom: Decimal,
    ) -> list[GoalTrajectoryItem]:
        goals_list, _ = await self._savings_svc.list_goals(
            user_id=user_id, status="active", page=1, page_size=25
        )
        now = datetime.now(UTC)
        today = now.date()
        results: list[GoalTrajectoryItem] = []

        active_goals = [g for g in goals_list if g.currency == currency]
        count = max(1, len(active_goals))
        realistic_pace = _q(current_monthly_savings / Decimal(count))
        optimistic_pace = _q((current_monthly_savings + reducible_headroom) / Decimal(count))
        conservative_pace = _q(realistic_pace * Decimal("0.75"))

        for goal in active_goals:
            _, _, _, remaining, required_mo, _, _, is_completed = compute_goal_metrics(
                target_amount=goal.target_amount,
                current_amount=goal.current_amount,
                created_at=goal.created_at,
                target_date=goal.target_date,
                now=now,
            )

            def _eta_months(pace: Decimal, rem: Decimal = remaining) -> int | None:
                if rem <= _ZERO:
                    return 0
                if pace <= _ZERO:
                    return None
                return int((rem / pace).to_integral_value(rounding=ROUND_CEILING))

            r_mo = _eta_months(realistic_pace)
            o_mo = _eta_months(optimistic_pace)
            c_mo = _eta_months(conservative_pace)

            target_d = (
                goal.target_date.date()
                if isinstance(goal.target_date, datetime)
                else goal.target_date
            )
            if is_completed:
                status_lbl = "completed"
            elif realistic_pace <= _ZERO:
                status_lbl = "insufficient_surplus"
            elif r_mo is not None and _add_months_date(today, r_mo) <= target_d:
                status_lbl = "on_track"
            else:
                status_lbl = "behind_pace"

            results.append(
                GoalTrajectoryItem(
                    goal_id=goal.id,
                    name=goal.name,
                    current_amount=_q(goal.current_amount),
                    target_amount=_q(goal.target_amount),
                    remaining_amount=remaining,
                    target_date=target_d,
                    required_monthly_contribution=required_mo,
                    current_pace_monthly=realistic_pace,
                    status_label=status_lbl,
                    realistic_months=r_mo,
                    optimistic_months=o_mo,
                    conservative_months=c_mo,
                    realistic_completion_date=(
                        _add_months_date(today, r_mo) if r_mo is not None else None
                    ),
                    optimistic_completion_date=(
                        _add_months_date(today, o_mo) if o_mo is not None else None
                    ),
                    conservative_completion_date=(
                        _add_months_date(today, c_mo) if c_mo is not None else None
                    ),
                )
            )
        return results

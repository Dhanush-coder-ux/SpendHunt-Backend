"""Configurable rule-based Financial Health Scoring engine (non-credit-score wellness metric)."""

from dataclasses import dataclass
from decimal import Decimal
from math import sqrt
from typing import Literal

HealthStatusLiteral = Literal["computed", "insufficient_data"]
HealthTierLiteral = Literal["strong", "good", "fair", "needs_attention", "insufficient_data"]
ComponentStatusLiteral = Literal["evaluated", "not_evaluated"]

HEALTH_DISCLAIMER = (
    "Informational personal financial wellness metric only; not a regulated credit score, "
    "lending decision, or regulated financial advice."
)


@dataclass(frozen=True, slots=True)
class HealthScoringConfig:
    """Configurable component weights and benchmark thresholds."""

    weight_savings_rate: int = 25
    weight_emergency_fund: int = 25
    weight_debt_to_income: int = 20
    weight_budget_discipline: int = 15
    weight_spending_consistency: int = 15
    target_savings_rate_pct: Decimal = Decimal("20.00")
    target_emergency_months: Decimal = Decimal("6.00")
    healthy_dti_limit_pct: Decimal = Decimal("35.00")
    min_transactions_required: int = 2


@dataclass(frozen=True, slots=True)
class EvaluatedComponent:
    """Single scored pillar of the Financial Health assessment."""

    key: str
    name: str
    status: ComponentStatusLiteral
    score: int | None
    weight: int
    raw_value: str | None
    benchmark: str
    explanation: str


@dataclass(frozen=True, slots=True)
class HealthEvaluationResult:
    """Complete evaluated financial health breakdown."""

    status: HealthStatusLiteral
    overall_score: int | None
    tier: HealthTierLiteral
    disclaimer: str
    missing_data_reasons: list[str]
    components: list[EvaluatedComponent]
    strengths: list[str]
    recommendations: list[str]


def _clamp_int(val: float) -> int:
    return max(0, min(100, int(round(val))))


def evaluate_financial_health_components(
    *,
    monthly_income: Decimal,
    monthly_expenses: Decimal,
    liquid_cash_balance: Decimal,
    monthly_debt_emi: Decimal,
    credit_card_outstanding: Decimal,
    active_budgets_count: int,
    budget_utilization_percent: Decimal,
    exceeded_budgets_count: int,
    weekly_expense_buckets: list[Decimal],
    total_posted_transactions: int,
    config: HealthScoringConfig | None = None,
) -> HealthEvaluationResult:
    """Evaluate all 5 health pillars deterministically and handle insufficient data safely."""
    cfg = config or HealthScoringConfig()
    missing_reasons: list[str] = []

    if total_posted_transactions < cfg.min_transactions_required:
        missing_reasons.append(
            f"At least {cfg.min_transactions_required} posted transactions are required "
            f"(found {total_posted_transactions})."
        )
    if monthly_income <= Decimal("0.00") and monthly_expenses <= Decimal("0.00"):
        missing_reasons.append(
            "Both trailing monthly income and expenses are zero; record cash flow first."
        )

    if missing_reasons:
        return HealthEvaluationResult(
            status="insufficient_data",
            overall_score=None,
            tier="insufficient_data",
            disclaimer=HEALTH_DISCLAIMER,
            missing_data_reasons=missing_reasons,
            components=[
                EvaluatedComponent(
                    key="savings_rate",
                    name="Monthly Savings Rate",
                    status="not_evaluated",
                    score=None,
                    weight=cfg.weight_savings_rate,
                    raw_value=None,
                    benchmark="Target >= 20%",
                    explanation="Insufficient income/expense history to evaluate savings rate.",
                ),
                EvaluatedComponent(
                    key="emergency_fund",
                    name="Emergency Fund Coverage",
                    status="not_evaluated",
                    score=None,
                    weight=cfg.weight_emergency_fund,
                    raw_value=None,
                    benchmark="Target >= 6 months of expenses",
                    explanation="Insufficient expense history to compute runway months.",
                ),
                EvaluatedComponent(
                    key="debt_to_income",
                    name="Debt-to-Income Ratio",
                    status="not_evaluated",
                    score=None,
                    weight=cfg.weight_debt_to_income,
                    raw_value=None,
                    benchmark="Recommended <= 35%",
                    explanation="Monthly income required to compute debt-to-income burden.",
                ),
                EvaluatedComponent(
                    key="budget_discipline",
                    name="Budget Discipline",
                    status="not_evaluated",
                    score=None,
                    weight=cfg.weight_budget_discipline,
                    raw_value=None,
                    benchmark="Within budget limits (<= 100%)",
                    explanation="Insufficient transaction activity for budget evaluation.",
                ),
                EvaluatedComponent(
                    key="spending_consistency",
                    name="Spending Consistency",
                    status="not_evaluated",
                    score=None,
                    weight=cfg.weight_spending_consistency,
                    raw_value=None,
                    benchmark="Stable weekly spending volatility",
                    explanation="Need at least 2 weeks of spending observations.",
                ),
            ],
            strengths=[],
            recommendations=[
                "Log recurring income and daily expense transactions to unlock your health score."
            ],
        )

    components: list[EvaluatedComponent] = []
    strengths: list[str] = []
    recommendations: list[str] = []

    # 1. Savings Rate
    if monthly_income > Decimal("0.00"):
        net_savings = monthly_income - monthly_expenses
        sr_pct = (net_savings / monthly_income) * Decimal("100.00")
        if sr_pct >= cfg.target_savings_rate_pct:
            # 20% -> 85, 35%+ -> 100
            bonus = min(15.0, float(sr_pct - cfg.target_savings_rate_pct))
            sr_score = _clamp_int(85.0 + bonus)
            strengths.append(f"Healthy savings rate of {sr_pct.quantize(Decimal('0.1'))}%.")
        elif sr_pct > Decimal("0.00"):
            sr_score = _clamp_int(
                35.0 + (float(sr_pct) / float(cfg.target_savings_rate_pct)) * 50.0
            )
            recommendations.append("Aim to save at least 20% of monthly income.")
        else:
            sr_score = _clamp_int(max(10.0, 35.0 + float(sr_pct) * 0.5))
            recommendations.append("Monthly expenses exceed income; review discretionary outflows.")
        components.append(
            EvaluatedComponent(
                key="savings_rate",
                name="Monthly Savings Rate",
                status="evaluated",
                score=sr_score,
                weight=cfg.weight_savings_rate,
                raw_value=f"{sr_pct.quantize(Decimal('0.01'))}%",
                benchmark="Target >= 20%",
                explanation=(
                    f"Net savings rate is {sr_pct.quantize(Decimal('0.01'))}% "
                    f"({net_savings.quantize(Decimal('0.01'))} saved on {monthly_income} income)."
                ),
            )
        )
    else:
        components.append(
            EvaluatedComponent(
                key="savings_rate",
                name="Monthly Savings Rate",
                status="not_evaluated",
                score=None,
                weight=cfg.weight_savings_rate,
                raw_value=None,
                benchmark="Target >= 20%",
                explanation="No posted income recorded in trailing 30 days.",
            )
        )
        recommendations.append("Record your monthly income to score savings rate accurately.")

    # 2. Emergency Fund Coverage
    if monthly_expenses > Decimal("0.00"):
        months_covered = max(Decimal("0.00"), liquid_cash_balance) / monthly_expenses
        if months_covered >= cfg.target_emergency_months:
            ef_score = 100
            strengths.append(
                f"Strong emergency runway of {months_covered.quantize(Decimal('0.1'))} months."
            )
        elif months_covered >= Decimal("3.00"):
            ratio = (months_covered - Decimal("3.00")) / Decimal("3.00")
            ef_score = _clamp_int(70.0 + float(ratio) * 30.0)
        elif months_covered >= Decimal("1.00"):
            ratio = (months_covered - Decimal("1.00")) / Decimal("2.00")
            ef_score = _clamp_int(40.0 + float(ratio) * 30.0)
            recommendations.append("Build liquid cash reserves toward 3-6 months of expenses.")
        else:
            ef_score = _clamp_int(15.0 + float(months_covered) * 25.0)
            recommendations.append("Liquid emergency fund covers under 1 month of expenses.")
        components.append(
            EvaluatedComponent(
                key="emergency_fund",
                name="Emergency Fund Coverage",
                status="evaluated",
                score=ef_score,
                weight=cfg.weight_emergency_fund,
                raw_value=f"{months_covered.quantize(Decimal('0.01'))} months",
                benchmark="Target >= 6.0 months",
                explanation=(
                    f"Liquid cash balances cover {months_covered.quantize(Decimal('0.01'))} months "
                    f"of current monthly expenses ({monthly_expenses})."
                ),
            )
        )
    else:
        components.append(
            EvaluatedComponent(
                key="emergency_fund",
                name="Emergency Fund Coverage",
                status="not_evaluated",
                score=None,
                weight=cfg.weight_emergency_fund,
                raw_value=None,
                benchmark="Target >= 6.0 months",
                explanation="Trailing monthly expenses are zero; coverage ratio unavailable.",
            )
        )

    # 3. Debt-to-Income Ratio (EMIs + minimum 5% credit card obligation)
    monthly_cc_burden = (credit_card_outstanding * Decimal("0.05")).quantize(Decimal("0.01"))
    total_monthly_debt = monthly_debt_emi + monthly_cc_burden
    if monthly_income > Decimal("0.00"):
        dti_pct = (total_monthly_debt / monthly_income) * Decimal("100.00")
        if dti_pct == Decimal("0.00"):
            dti_score = 100
            strengths.append("Zero monthly loan or card debt service burden.")
        elif dti_pct <= Decimal("20.00"):
            dti_score = _clamp_int(100.0 - float(dti_pct) * 0.6)
            strengths.append(f"Low debt-to-income ratio ({dti_pct.quantize(Decimal('0.1'))}%).")
        elif dti_pct <= cfg.healthy_dti_limit_pct:
            dti_score = _clamp_int(88.0 - float(dti_pct - Decimal("20.00")) * 1.2)
        elif dti_pct <= Decimal("50.00"):
            dti_score = _clamp_int(70.0 - float(dti_pct - Decimal("35.00")) * 2.0)
            recommendations.append("Debt obligations exceed 35% of income; prioritize repayments.")
        else:
            dti_score = _clamp_int(max(10.0, 40.0 - float(dti_pct - Decimal("50.00")) * 0.8))
            recommendations.append("High debt burden (>50% DTI); avoid new liabilities.")
        components.append(
            EvaluatedComponent(
                key="debt_to_income",
                name="Debt-to-Income Ratio",
                status="evaluated",
                score=dti_score,
                weight=cfg.weight_debt_to_income,
                raw_value=f"{dti_pct.quantize(Decimal('0.01'))}%",
                benchmark="Recommended <= 35%",
                explanation=(
                    f"Monthly EMI ({monthly_debt_emi}) plus card servicing ({monthly_cc_burden}) "
                    f"is {dti_pct.quantize(Decimal('0.01'))}% of monthly income."
                ),
            )
        )
    else:
        components.append(
            EvaluatedComponent(
                key="debt_to_income",
                name="Debt-to-Income Ratio",
                status="not_evaluated",
                score=None,
                weight=cfg.weight_debt_to_income,
                raw_value=None,
                benchmark="Recommended <= 35%",
                explanation="Monthly income missing; debt-to-income could not be computed.",
            )
        )

    # 4. Budget Discipline
    if active_budgets_count > 0:
        if exceeded_budgets_count == 0 and budget_utilization_percent <= Decimal("85.00"):
            bd_score = 95
            strengths.append("All active budgets are well within limits.")
        elif exceeded_budgets_count == 0 and budget_utilization_percent <= Decimal("100.00"):
            bd_score = 80
        else:
            overrun_penalty = max(0.0, float(budget_utilization_percent - Decimal("100.00")) * 0.8)
            exceed_penalty = exceeded_budgets_count * 12.0
            bd_score = _clamp_int(max(15.0, 75.0 - overrun_penalty - exceed_penalty))
            recommendations.append(
                f"{exceeded_budgets_count} active budget(s) exceeded limits; adjust caps or spend."
            )
        components.append(
            EvaluatedComponent(
                key="budget_discipline",
                name="Budget Discipline",
                status="evaluated",
                score=bd_score,
                weight=cfg.weight_budget_discipline,
                raw_value=f"{budget_utilization_percent}%",
                benchmark="<= 100% utilization across budgets",
                explanation=(
                    f"Overall utilization is {budget_utilization_percent}% across "
                    f"{active_budgets_count} active budget(s) ({exceeded_budgets_count} exceeded)."
                ),
            )
        )
    else:
        components.append(
            EvaluatedComponent(
                key="budget_discipline",
                name="Budget Discipline",
                status="not_evaluated",
                score=None,
                weight=cfg.weight_budget_discipline,
                raw_value=None,
                benchmark="Create active budgets",
                explanation="No active budgets configured for this period.",
            )
        )

    # 5. Spending Consistency (Coefficient of Variation across active weeks)
    non_zero_weeks = [w for w in weekly_expense_buckets if w > Decimal("0.00")]
    if len(non_zero_weeks) >= 2:
        mean_w = sum(non_zero_weeks, Decimal("0.00")) / Decimal(len(non_zero_weeks))
        var = sum(float(w - mean_w) ** 2 for w in non_zero_weeks) / len(non_zero_weeks)
        cv = sqrt(var) / float(mean_w) if mean_w > Decimal("0.00") else 0.0
        if cv <= 0.25:
            sc_score = 95
            strengths.append("Consistent weekly spending pace.")
        elif cv <= 0.50:
            sc_score = _clamp_int(95.0 - ((cv - 0.25) / 0.25) * 20.0)
        else:
            sc_score = _clamp_int(max(25.0, 75.0 - (cv - 0.50) * 40.0))
            recommendations.append(
                "Weekly spending shows high variance; watch large spike purchases."
            )
        components.append(
            EvaluatedComponent(
                key="spending_consistency",
                name="Spending Consistency",
                status="evaluated",
                score=sc_score,
                weight=cfg.weight_spending_consistency,
                raw_value=f"CV {cv:.2f}",
                benchmark="CV <= 0.35 across weeks",
                explanation=(
                    f"Weekly expense coefficient of variation is {cv:.2f} "
                    f"over {len(non_zero_weeks)} weeks."
                ),
            )
        )
    else:
        components.append(
            EvaluatedComponent(
                key="spending_consistency",
                name="Spending Consistency",
                status="not_evaluated",
                score=None,
                weight=cfg.weight_spending_consistency,
                raw_value=None,
                benchmark=">= 2 weeks of expenses",
                explanation="Fewer than 2 active spending weeks recorded.",
            )
        )

    evaluated = [c for c in components if c.status == "evaluated" and c.score is not None]
    if not evaluated:
        return HealthEvaluationResult(
            status="insufficient_data",
            overall_score=None,
            tier="insufficient_data",
            disclaimer=HEALTH_DISCLAIMER,
            missing_data_reasons=["No scoring components had sufficient underlying observations."],
            components=components,
            strengths=[],
            recommendations=recommendations,
        )

    total_weight = sum(c.weight for c in evaluated)
    weighted_sum = sum((c.score or 0) * c.weight for c in evaluated)
    overall = _clamp_int(weighted_sum / total_weight)

    tier: HealthTierLiteral
    if overall >= 80:
        tier = "strong"
    elif overall >= 65:
        tier = "good"
    elif overall >= 45:
        tier = "fair"
    else:
        tier = "needs_attention"

    return HealthEvaluationResult(
        status="computed",
        overall_score=overall,
        tier=tier,
        disclaimer=HEALTH_DISCLAIMER,
        missing_data_reasons=[],
        components=components,
        strengths=strengths,
        recommendations=recommendations,
    )

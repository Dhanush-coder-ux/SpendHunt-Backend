"""Savings improvement rules grounded in verified capacity."""

from decimal import Decimal

from app.core.constants import MONEY_QUANTIZE
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import FinancialIntelligenceBundle

_ZERO = Decimal("0.00")


def _q(v: Decimal) -> Decimal:
    return v.quantize(MONEY_QUANTIZE)


def evaluate_savings_rules(bundle: FinancialIntelligenceBundle) -> list[RecommendationCandidate]:
    """Recommend feasible monthly savings increases never exceeding verified capacity."""
    sv = bundle.savings
    cur = bundle.currency
    if sv.monthly_income <= _ZERO or sv.monthly_savings_gap <= Decimal("50.00"):
        return []

    feasible_bump = min(sv.monthly_savings_gap, sv.max_feasible_monthly_savings)
    if feasible_bump <= _ZERO:
        return []

    return [
        RecommendationCandidate(
            category="savings_improvement",
            dedupe_key=f"savings_gap:{cur}",
            currency=cur,
            title=f"Close monthly savings gap by {cur} {feasible_bump}",
            description=(
                f"Your savings rate is {sv.current_savings_rate_percent}% vs your "
                f"{sv.target_savings_rate_percent}% target. Shifting {cur} {feasible_bump}/month "
                "remains within verified cashflow capacity."
            ),
            estimated_monthly_impact=feasible_bump,
            estimated_annual_impact=_q(feasible_bump * Decimal("12")),
            urgency_signal=Decimal("0.74"),
            risk_signal=Decimal("0.45"),
            goal_alignment_signal=Decimal("0.92"),
            evidence_strength=Decimal("0.88"),
            recommendation_payload={
                "current_rate_percent": str(sv.current_savings_rate_percent),
                "target_rate_percent": str(sv.target_savings_rate_percent),
                "feasible_monthly_addition": str(feasible_bump),
            },
            evidence_metadata={
                "monthly_income": str(sv.monthly_income),
                "current_monthly_savings": str(sv.current_monthly_savings),
                "max_feasible_monthly_savings": str(sv.max_feasible_monthly_savings),
            },
            default_action_steps=[
                {
                    "title": "Schedule payday savings transfer",
                    "description": f"Move {cur} {feasible_bump} to a dedicated savings account.",
                },
                {
                    "title": "Apply top discretionary spending cuts",
                    "description": "Trim top non-essential spending categories by 10-15%.",
                },
            ],
        )
    ]

"""Savings goal trajectory & pace optimization rules."""

from decimal import Decimal

from app.core.constants import MONEY_QUANTIZE
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import FinancialIntelligenceBundle

_ZERO = Decimal("0.00")


def _q(v: Decimal) -> Decimal:
    return v.quantize(MONEY_QUANTIZE)


def evaluate_goal_rules(bundle: FinancialIntelligenceBundle) -> list[RecommendationCandidate]:
    """Identify behind-pace savings goals and compute realistic contribution adjustments."""
    out: list[RecommendationCandidate] = []
    cur = bundle.currency
    behind = [g for g in bundle.goals if g.status_label in ("behind_pace", "insufficient_surplus")]
    for g in behind[:2]:
        gap = _q(max(_ZERO, g.required_monthly_contribution - g.current_pace_monthly))
        feasible_gap = min(gap, bundle.savings.max_feasible_monthly_savings)
        if feasible_gap <= _ZERO and g.status_label == "behind_pace":
            continue
        out.append(
            RecommendationCandidate(
                category="savings_goal_optimization",
                dedupe_key=f"goal_pace:{g.goal_id}",
                currency=cur,
                title=f"Boost pace for savings goal '{g.name}'",
                description=(
                    f"'{g.name}' needs {cur} {g.required_monthly_contribution}/month by "
                    f"{g.target_date.isoformat()}, compared to current pace "
                    f"{cur} {g.current_pace_monthly}/month."
                ),
                estimated_monthly_impact=feasible_gap,
                estimated_annual_impact=_q(feasible_gap * Decimal("12")),
                urgency_signal=Decimal("0.72"),
                risk_signal=Decimal("0.40"),
                goal_alignment_signal=Decimal("0.98"),
                evidence_strength=Decimal("0.90"),
                recommendation_payload={
                    "goal_id": str(g.goal_id),
                    "required_monthly": str(g.required_monthly_contribution),
                    "current_pace": str(g.current_pace_monthly),
                    "optimistic_months": g.optimistic_months,
                    "conservative_months": g.conservative_months,
                },
                evidence_metadata={
                    "remaining_amount": str(g.remaining_amount),
                    "status_label": g.status_label,
                },
            )
        )
    return out

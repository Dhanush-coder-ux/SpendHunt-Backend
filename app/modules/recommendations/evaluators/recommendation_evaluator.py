"""Quality & hallucination guardrails checking generated recommendations."""

from decimal import Decimal

from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import FinancialIntelligenceBundle


def filter_safe_recommendations(
    *,
    candidates: list[RecommendationCandidate],
    bundle: FinancialIntelligenceBundle,
) -> list[RecommendationCandidate]:
    """Validate candidates against capacity & evidence invariants."""
    safe: list[RecommendationCandidate] = []
    max_cap = bundle.savings.max_feasible_monthly_savings
    for c in candidates:
        if c.category == "savings_improvement" and c.estimated_monthly_impact > max_cap + Decimal(
            "1.00"
        ):
            continue
        if not c.title.strip() or not c.description.strip():
            continue
        safe.append(c)
    return safe

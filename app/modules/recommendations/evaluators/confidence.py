"""Deterministic data-quality and evidence-strength confidence evaluator."""

from decimal import Decimal

from app.modules.recommendations.rules.candidate import RecommendationCandidate

_CONF_QUANT = Decimal("0.0001")


def compute_recommendation_confidence(
    *,
    candidate: RecommendationCandidate,
    data_quality_score: Decimal,
) -> Decimal:
    """Compute bounded [0, 1] confidence from data quality and rule evidence strength."""
    weighted = Decimal("0.45") * data_quality_score + Decimal("0.55") * candidate.evidence_strength
    clamped = min(Decimal("1.0000"), max(Decimal("0.1500"), weighted))
    return clamped.quantize(_CONF_QUANT)

"""Transparent configurable multi-factor recommendation priority scoring."""

from dataclasses import dataclass
from decimal import Decimal

from app.modules.recommendations.evaluators.confidence import compute_recommendation_confidence
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import RecommendationPriorityLiteral

_SCORE_QUANT = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class ScoringWeights:
    """Configurable weights summing to 1.00 for transparent prioritization."""

    impact: Decimal = Decimal("0.28")
    urgency: Decimal = Decimal("0.22")
    risk: Decimal = Decimal("0.20")
    goal_alignment: Decimal = Decimal("0.15")
    confidence: Decimal = Decimal("0.15")


@dataclass(frozen=True, slots=True)
class ScoredRecommendation:
    """Candidate paired with exact score breakdown, confidence, and priority label."""

    candidate: RecommendationCandidate
    priority: RecommendationPriorityLiteral
    priority_score: Decimal
    confidence_score: Decimal
    priority_explanation: str


def score_candidate(
    *,
    candidate: RecommendationCandidate,
    monthly_income: Decimal,
    data_quality_score: Decimal,
    category_weight: float = 1.0,
    weights: ScoringWeights | None = None,
) -> ScoredRecommendation:
    """Compute transparent deterministic score (NOT an ML probability)."""
    w = weights or ScoringWeights()
    ref_base = max(monthly_income, Decimal("10000.00"))
    norm_impact = min(
        Decimal("1.0000"),
        max(Decimal("0.0500"), candidate.estimated_monthly_impact / (ref_base * Decimal("0.20"))),
    )
    confidence = compute_recommendation_confidence(
        candidate=candidate,
        data_quality_score=data_quality_score,
    )
    base_score = (
        w.impact * norm_impact
        + w.urgency * candidate.urgency_signal
        + w.risk * candidate.risk_signal
        + w.goal_alignment * candidate.goal_alignment_signal
        + w.confidence * confidence
    )
    pref_mult = Decimal(str(min(1.50, max(0.30, category_weight))))
    final_score = min(Decimal("1.0000"), max(Decimal("0.0000"), base_score * pref_mult)).quantize(
        _SCORE_QUANT
    )

    if final_score >= Decimal("0.7800") or candidate.risk_signal >= Decimal("0.90"):
        prio: RecommendationPriorityLiteral = "critical"
    elif final_score >= Decimal("0.6000"):
        prio = "high"
    elif final_score >= Decimal("0.4000"):
        prio = "medium"
    else:
        prio = "low"

    explanation = (
        f"Assigned '{prio}' priority (score {final_score}) based on verified monthly impact "
        f"({candidate.currency} {candidate.estimated_monthly_impact}), "
        f"urgency ({candidate.urgency_signal}), risk exposure ({candidate.risk_signal}), "
        f"goal alignment ({candidate.goal_alignment_signal}), "
        f"and evidence confidence ({confidence}); preference multiplier={pref_mult:.2f}."
    )
    return ScoredRecommendation(
        candidate=candidate,
        priority=prio,
        priority_score=final_score,
        confidence_score=confidence,
        priority_explanation=explanation,
    )

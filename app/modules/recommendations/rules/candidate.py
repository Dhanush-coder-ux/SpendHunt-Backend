"""Intermediate candidate structure emitted by deterministic M8 rule evaluators."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.modules.recommendations.schemas import RecommendationCategoryLiteral


@dataclass(slots=True)
class RecommendationCandidate:
    """Unsorted rule output carrying verified Decimal evidence & impact estimates."""

    category: RecommendationCategoryLiteral
    dedupe_key: str
    currency: str
    title: str
    description: str
    estimated_monthly_impact: Decimal
    estimated_annual_impact: Decimal
    urgency_signal: Decimal  # 0.00 to 1.00
    risk_signal: Decimal  # 0.00 to 1.00
    goal_alignment_signal: Decimal  # 0.00 to 1.00
    evidence_strength: Decimal  # 0.00 to 1.00
    recommendation_payload: dict[str, Any] = field(default_factory=dict)
    evidence_metadata: dict[str, Any] = field(default_factory=dict)
    default_action_steps: list[dict[str, str]] = field(default_factory=list)

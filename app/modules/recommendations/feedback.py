"""Deterministic feedback personalization adjusting category priority weights safely."""

from app.modules.recommendations.models import RecommendationPreference
from app.modules.recommendations.schemas import FeedbackTypeLiteral


def apply_feedback_to_preferences(
    *,
    preference: RecommendationPreference,
    category: str,
    feedback_type: FeedbackTypeLiteral,
) -> dict[str, float]:
    """Adjust deterministic category multiplier cleanly inside [0.40, 1.40]."""
    weights = dict(preference.category_weights or {})
    current = float(weights.get(category, 1.0))

    if feedback_type in ("accepted", "helpful", "completed"):
        updated = min(1.40, current + 0.10)
    else:  # rejected, dismissed, not_helpful
        updated = max(0.40, current - 0.12)

    weights[category] = round(updated, 2)
    preference.category_weights = weights
    return weights

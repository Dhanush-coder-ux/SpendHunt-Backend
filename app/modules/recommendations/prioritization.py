"""Recommendation filtering, deduplication, cooldown enforcement, and top-N ranking."""

from datetime import UTC, datetime, timedelta

from app.modules.recommendations.scoring import ScoredRecommendation


def select_prioritized_recommendations(
    *,
    scored: list[ScoredRecommendation],
    disabled_categories: set[str],
    active_dedupe_keys: set[str],
    cooldown_dedupe_keys: set[str],
    max_recommendations: int = 8,
    force_refresh: bool = False,
) -> list[ScoredRecommendation]:
    """Enforce disabled categories, deduplication, cooldowns, and top-N cap."""
    seen: set[str] = set()
    eligible: list[ScoredRecommendation] = []
    for item in sorted(scored, key=lambda x: x.priority_score, reverse=True):
        c = item.candidate
        if c.category in disabled_categories:
            continue
        if c.dedupe_key in seen:
            continue
        if not force_refresh and (
            c.dedupe_key in active_dedupe_keys or c.dedupe_key in cooldown_dedupe_keys
        ):
            continue
        seen.add(c.dedupe_key)
        eligible.append(item)

    return eligible[:max_recommendations]


def compute_expiry_timestamp(category: str, now: datetime | None = None) -> datetime:
    """Assign category-appropriate validity horizon before auto-expiration."""
    ref = now or datetime.now(UTC)
    if category in ("financial_risk_warnings", "cash_flow_management", "budget_optimization"):
        return ref + timedelta(days=14)
    if category in ("spending_optimization", "subscription_optimization"):
        return ref + timedelta(days=21)
    return ref + timedelta(days=30)

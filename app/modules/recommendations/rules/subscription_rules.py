"""Subscription and recurring commitment optimization rules."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.subscriptions.service import SubscriptionService

_ZERO = Decimal("0.00")


def _q(v: Decimal) -> Decimal:
    return v.quantize(MONEY_QUANTIZE)


async def evaluate_subscription_rules(
    *,
    session: AsyncSession,
    user_id: UUID,
    currency: str,
    monthly_income: Decimal,
) -> list[RecommendationCandidate]:
    """Identify high recurring subscription load relative to verified income or obligations."""
    sub_svc = SubscriptionService(session)
    sub_ov = await sub_svc.get_overview(user_id=user_id, currency=currency)
    if sub_ov.active_count <= 0 or sub_ov.monthly_recurring_total <= _ZERO:
        return []

    subs, _ = await sub_svc.list_subscriptions(
        user_id=user_id, status="active", page=1, page_size=25
    )
    high_share = monthly_income > _ZERO and (
        sub_ov.monthly_recurring_total >= monthly_income * Decimal("0.10")
    )
    if not high_share and sub_ov.active_count < 3:
        return []

    potential_trim = _q(sub_ov.monthly_recurring_total * Decimal("0.20"))
    top_names = [s.name for s in subs[:3]]
    return [
        RecommendationCandidate(
            category="subscription_optimization",
            dedupe_key=f"subscriptions_audit:{currency}:{sub_ov.active_count}",
            currency=currency,
            title=f"Audit {sub_ov.active_count} active recurring subscriptions",
            description=(
                f"Active subscriptions cost {currency} {sub_ov.monthly_recurring_total}/month "
                f"({currency} {sub_ov.yearly_recurring_total}/year). Reviewing low-usage plans "
                f"could recover roughly {currency} {potential_trim}/month."
            ),
            estimated_monthly_impact=potential_trim,
            estimated_annual_impact=_q(potential_trim * Decimal("12")),
            urgency_signal=Decimal("0.60"),
            risk_signal=Decimal("0.35"),
            goal_alignment_signal=Decimal("0.70"),
            evidence_strength=Decimal("0.92"),
            recommendation_payload={
                "active_count": sub_ov.active_count,
                "monthly_recurring_total": str(sub_ov.monthly_recurring_total),
                "sample_subscriptions": top_names,
            },
            evidence_metadata={"annual_projected": str(sub_ov.yearly_recurring_total)},
        )
    ]

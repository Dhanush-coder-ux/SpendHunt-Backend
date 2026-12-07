"""Budget utilization and overrun optimization rules using BudgetService."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.budgets.service import BudgetService
from app.modules.recommendations.rules.candidate import RecommendationCandidate

_ZERO = Decimal("0.00")


def _q(v: Decimal) -> Decimal:
    return v.quantize(MONEY_QUANTIZE)


async def evaluate_budget_rules(
    *,
    session: AsyncSession,
    user_id: UUID,
    currency: str,
) -> list[RecommendationCandidate]:
    """Inspect active budgets for threshold breaches or exceeded caps."""
    overview = await BudgetService(session).get_overview(user_id=user_id, currency=currency)
    out: list[RecommendationCandidate] = []
    for b in overview.budgets:
        if b.is_exceeded or b.is_threshold_breached:
            overrun = _q(max(_ZERO, b.spent_amount - b.total_amount))
            impact = overrun if overrun > _ZERO else _q(b.total_amount * Decimal("0.10"))
            out.append(
                RecommendationCandidate(
                    category="budget_optimization",
                    dedupe_key=f"budget_alert:{b.id}",
                    currency=currency,
                    title=f"Rebalance budget '{b.name}' ({b.spending_percentage}% used)",
                    description=(
                        f"Budget '{b.name}' has spent {currency} {b.spent_amount} of "
                        f"{currency} {b.total_amount} ({b.spending_percentage}%)."
                    ),
                    estimated_monthly_impact=impact,
                    estimated_annual_impact=_q(impact * Decimal("12")),
                    urgency_signal=Decimal("0.92") if b.is_exceeded else Decimal("0.75"),
                    risk_signal=Decimal("0.80") if b.is_exceeded else Decimal("0.55"),
                    goal_alignment_signal=Decimal("0.75"),
                    evidence_strength=Decimal("0.95"),
                    recommendation_payload={
                        "budget_id": str(b.id),
                        "utilization_percent": str(b.spending_percentage),
                        "is_exceeded": b.is_exceeded,
                    },
                    evidence_metadata={
                        "spent_amount": str(b.spent_amount),
                        "total_limit": str(b.total_amount),
                    },
                )
            )
    return out[:2]

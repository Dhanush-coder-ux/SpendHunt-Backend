"""Emergency fund liquidity and coverage adequacy rules."""

from decimal import Decimal

from app.core.constants import MONEY_QUANTIZE
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import FinancialIntelligenceBundle

_ZERO = Decimal("0.00")


def _q(v: Decimal) -> Decimal:
    return v.quantize(MONEY_QUANTIZE)


def evaluate_emergency_fund_rules(
    bundle: FinancialIntelligenceBundle,
) -> list[RecommendationCandidate]:
    """Emit emergency reserve recommendations when liquid cash falls short of target months."""
    ef = bundle.emergency_fund
    cur = bundle.currency
    if ef.required_emergency_fund <= _ZERO or ef.shortfall_amount <= Decimal("100.00"):
        return []

    urgency = Decimal("0.95") if ef.months_covered < Decimal("1.50") else Decimal("0.80")
    risk = Decimal("0.90") if ef.months_covered < Decimal("1.50") else Decimal("0.65")
    contrib = ef.recommended_monthly_contribution

    return [
        RecommendationCandidate(
            category="emergency_fund_planning",
            dedupe_key=f"emergency_fund:{cur}:{ef.target_months}m",
            currency=cur,
            title=(
                f"Build {ef.target_months}-month liquid emergency fund "
                f"({ef.coverage_percentage}% funded)"
            ),
            description=(
                f"Liquid cash covers {ef.months_covered} months "
                f"({cur} {ef.liquid_emergency_balance}) "
                f"of essential outflows vs {cur} {ef.required_emergency_fund} target. "
                + (
                    f"Setting aside {cur} {contrib}/month reaches target in "
                    f"{ef.estimated_months_to_target} months."
                    if contrib > _ZERO and ef.estimated_months_to_target is not None
                    else "Build positive monthly surplus to begin funding this reserve."
                )
            ),
            estimated_monthly_impact=contrib,
            estimated_annual_impact=_q(min(ef.shortfall_amount, contrib * Decimal("12"))),
            urgency_signal=urgency,
            risk_signal=risk,
            goal_alignment_signal=Decimal("0.90"),
            evidence_strength=Decimal("0.92"),
            recommendation_payload={
                "target_months": ef.target_months,
                "required_amount": str(ef.required_emergency_fund),
                "shortfall_amount": str(ef.shortfall_amount),
                "recommended_monthly_contribution": str(contrib),
            },
            evidence_metadata={
                "liquid_balance": str(ef.liquid_emergency_balance),
                "investments_excluded": str(ef.investment_holdings_excluded),
                "essential_monthly": str(ef.monthly_essential_expenses),
            },
            default_action_steps=[
                {
                    "title": "Review essential monthly expenses",
                    "description": f"Verify baseline {cur} {ef.monthly_essential_expenses}/month.",
                },
                {
                    "title": "Automate liquid emergency contribution",
                    "description": f"Target {cur} {contrib}/month in liquid cash or savings.",
                },
                {
                    "title": "Track monthly reserve milestone",
                    "description": (
                        "Review coverage percentage at month-end without touching volatile equity."
                    ),
                },
            ],
        )
    ]

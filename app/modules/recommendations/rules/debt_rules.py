"""Debt optimization rules comparing Avalanche vs Snowball without auto-repayment."""

from decimal import Decimal

from app.core.constants import MONEY_QUANTIZE
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import FinancialIntelligenceBundle

_ZERO = Decimal("0.00")


def _q(v: Decimal) -> Decimal:
    return v.quantize(MONEY_QUANTIZE)


def evaluate_debt_rules(bundle: FinancialIntelligenceBundle) -> list[RecommendationCandidate]:
    """Emit prioritized debt reduction insights using verified loan rates & EMIs."""
    debt = bundle.debt
    cur = bundle.currency
    if debt.active_loans_count == 0 or debt.total_outstanding_principal <= _ZERO:
        return []

    av = debt.avalanche_comparison
    extra_pmt = Decimal(str(av.get("extra_monthly_payment", "0.00"))) if av else _ZERO
    interest_saved = Decimal(str(av.get("interest_saved", "0.00"))) if av else _ZERO
    months_saved = int(av.get("months_saved", 0)) if av else 0
    target_name = str(av.get("target_loan_name", "highest-rate loan")) if av else "active debt"
    target_rate = str(av.get("annual_interest_rate", "N/A")) if av else "N/A"

    monthly_benefit = (
        _q(interest_saved / Decimal(max(1, months_saved)))
        if interest_saved > _ZERO and months_saved > 0
        else _q(debt.total_monthly_emi * Decimal("0.05"))
    )

    desc = (
        f"You carry {debt.active_loans_count} active loan(s) totaling {cur} "
        f"{debt.total_outstanding_principal} (EMI {cur} {debt.total_monthly_emi}/month, "
        f"DTI {debt.debt_to_income_percent}%). "
    )
    if av and extra_pmt > _ZERO:
        desc += (
            f"Debt Avalanche on '{target_name}' ({target_rate}% APR) with {cur} {extra_pmt}/month "
            f"extra saves {cur} {interest_saved} in interest and {months_saved} month(s)."
        )
    else:
        desc += debt.refinancing_assessment

    return [
        RecommendationCandidate(
            category="debt_reduction",
            dedupe_key=f"debt_avalanche:{cur}:{debt.active_loans_count}",
            currency=cur,
            title=f"Prioritize Debt Avalanche repayment on {target_name}",
            description=desc,
            estimated_monthly_impact=monthly_benefit,
            estimated_annual_impact=_q(monthly_benefit * Decimal("12")),
            urgency_signal=Decimal("0.88")
            if debt.debt_to_income_percent >= Decimal("35.00")
            else Decimal("0.68"),
            risk_signal=Decimal("0.82")
            if debt.debt_to_income_percent >= Decimal("35.00")
            else Decimal("0.50"),
            goal_alignment_signal=Decimal("0.75"),
            evidence_strength=Decimal("0.94"),
            recommendation_payload={
                "avalanche": av,
                "snowball": debt.snowball_comparison,
                "refinancing_assessment": debt.refinancing_assessment,
            },
            evidence_metadata={
                "total_outstanding": str(debt.total_outstanding_principal),
                "total_emi": str(debt.total_monthly_emi),
                "dti_percent": str(debt.debt_to_income_percent),
            },
            default_action_steps=[
                {
                    "title": f"Verify prepayment terms on {target_name}",
                    "description": "Confirm zero foreclosure penalty on floating-rate loans.",
                },
                {
                    "title": "Simulate extra monthly principal payment",
                    "description": (
                        "Run a What-If debt repayment simulation before committing cash."
                    ),
                },
            ],
        )
    ]

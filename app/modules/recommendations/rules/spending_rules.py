"""Spending optimization, cash-flow risk, and financial health warning rules."""

from decimal import Decimal

from app.core.constants import MONEY_QUANTIZE
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import FinancialIntelligenceBundle

_ZERO = Decimal("0.00")


def _q(v: Decimal) -> Decimal:
    return v.quantize(MONEY_QUANTIZE)


def evaluate_spending_rules(bundle: FinancialIntelligenceBundle) -> list[RecommendationCandidate]:
    """Generate spending optimization, cash-flow, health, and risk warning candidates."""
    out: list[RecommendationCandidate] = []
    sp = bundle.spending
    cur = bundle.currency

    # 1. Spending optimization on unusual or high-share categories
    if sp.unusual_categories:
        top_u = sp.unusual_categories[0]
        cat_name = str(top_u.get("category_name", "Discretionary"))
        cur_amt = Decimal(str(top_u.get("current_amount", "0.00")))
        mo_save = _q(cur_amt * Decimal("0.15"))
        if mo_save > _ZERO:
            out.append(
                RecommendationCandidate(
                    category="spending_optimization",
                    dedupe_key=f"spending_spike:{cur}:{cat_name.lower()}",
                    currency=cur,
                    title=f"Trim {cat_name} spend after recent increase",
                    description=(
                        f"{top_u.get('reason', '')} Reducing {cat_name} by 15% can free "
                        f"{cur} {mo_save}/month."
                    ).strip(),
                    estimated_monthly_impact=mo_save,
                    estimated_annual_impact=_q(mo_save * Decimal("12")),
                    urgency_signal=Decimal("0.78"),
                    risk_signal=Decimal("0.55"),
                    goal_alignment_signal=Decimal("0.65"),
                    evidence_strength=Decimal("0.88") if sp.minimum_data_met else Decimal("0.55"),
                    recommendation_payload={"category": cat_name, "suggested_cut_percent": "15.00"},
                    evidence_metadata={"unusual_category": top_u},
                    default_action_steps=[
                        {
                            "title": f"Audit recent {cat_name} transactions",
                            "description": "Identify top discretionary merchants.",
                        },
                        {
                            "title": f"Cap weekly {cat_name} spend",
                            "description": f"Target {cur} {mo_save}/month savings.",
                        },
                    ],
                )
            )
    elif sp.top_categories and sp.monthly_total_spend > _ZERO:
        top_c = sp.top_categories[0]
        cat_name = str(top_c["category_name"])
        amt = Decimal(str(top_c["amount"]))
        mo_save = _q(amt * Decimal("0.10"))
        if mo_save >= Decimal("50.00"):
            out.append(
                RecommendationCandidate(
                    category="spending_optimization",
                    dedupe_key=f"top_spend_opt:{cur}:{cat_name.lower()}",
                    currency=cur,
                    title=f"Optimize highest spending category: {cat_name}",
                    description=(
                        f"{cat_name} represents {top_c['share_percent']}% of monthly spending "
                        f"({cur} {amt}). A 10% reduction saves {cur} {mo_save}/month."
                    ),
                    estimated_monthly_impact=mo_save,
                    estimated_annual_impact=_q(mo_save * Decimal("12")),
                    urgency_signal=Decimal("0.55"),
                    risk_signal=Decimal("0.35"),
                    goal_alignment_signal=Decimal("0.60"),
                    evidence_strength=Decimal("0.80") if sp.minimum_data_met else Decimal("0.50"),
                    recommendation_payload={"category": cat_name, "suggested_cut_percent": "10.00"},
                    evidence_metadata={"top_category": top_c},
                )
            )

    # 2. Cash-flow deficit or thin margin rule
    if sp.monthly_income > _ZERO and sp.expense_to_income_ratio >= Decimal("0.90"):
        deficit_or_buffer = _q(
            max(_ZERO, sp.monthly_total_spend - sp.monthly_income * Decimal("0.80"))
        )
        exp_pct = (sp.expense_to_income_ratio * Decimal("100")).quantize(MONEY_QUANTIZE)
        out.append(
            RecommendationCandidate(
                category="cash_flow_management",
                dedupe_key=f"cashflow_pressure:{cur}",
                currency=cur,
                title="Rebalance monthly cash-flow outflow ratio",
                description=(
                    f"Expenses are {exp_pct}% of monthly income "
                    f"({cur} {sp.monthly_total_spend} vs {cur} {sp.monthly_income}). "
                    "Lower recurring and discretionary outflows to restore a 20% monthly buffer."
                ),
                estimated_monthly_impact=deficit_or_buffer,
                estimated_annual_impact=_q(deficit_or_buffer * Decimal("12")),
                urgency_signal=Decimal("0.92"),
                risk_signal=Decimal("0.90"),
                goal_alignment_signal=Decimal("0.75"),
                evidence_strength=Decimal("0.90"),
                recommendation_payload={"expense_to_income_ratio": str(sp.expense_to_income_ratio)},
                evidence_metadata={
                    "monthly_income": str(sp.monthly_income),
                    "monthly_spend": str(sp.monthly_total_spend),
                },
            )
        )

    # 3. Financial risk warning (credit card / negative cushion / high DTI)
    if bundle.debt.credit_card_liabilities > _ZERO or bundle.debt.debt_to_income_percent >= Decimal(
        "40.00"
    ):
        cc_amt = bundle.debt.credit_card_liabilities
        est_interest_save = (
            _q(cc_amt * Decimal("0.03"))
            if cc_amt > _ZERO
            else _q(bundle.debt.total_monthly_emi * Decimal("0.10"))
        )
        out.append(
            RecommendationCandidate(
                category="financial_risk_warnings",
                dedupe_key=f"risk_leverage_warning:{cur}",
                currency=cur,
                title="High debt or revolving credit card risk alert",
                description=(
                    f"Credit card liabilities ({cur} {cc_amt}) or EMI-to-income "
                    f"({bundle.debt.debt_to_income_percent}%) elevate cash-flow fragility."
                ),
                estimated_monthly_impact=est_interest_save,
                estimated_annual_impact=_q(est_interest_save * Decimal("12")),
                urgency_signal=Decimal("0.95"),
                risk_signal=Decimal("0.95"),
                goal_alignment_signal=Decimal("0.60"),
                evidence_strength=Decimal("0.92"),
                recommendation_payload={
                    "credit_card_liabilities": str(cc_amt),
                    "dti_percent": str(bundle.debt.debt_to_income_percent),
                },
                evidence_metadata={
                    "credit_card_liabilities": str(cc_amt),
                    "dti_percent": str(bundle.debt.debt_to_income_percent),
                },
            )
        )

    # 4. Financial health score uplift rule
    if bundle.health_score is not None and bundle.health_score < 70:
        out.append(
            RecommendationCandidate(
                category="financial_health_improvement",
                dedupe_key=f"health_score_uplift:{cur}",
                currency=cur,
                title=f"Raise Financial Health wellness score ({bundle.health_score}/100)",
                description=(
                    f"Your current informational Financial Health wellness tier is "
                    f"'{bundle.health_tier}'. Focusing on emergency reserves, budget discipline, "
                    "and debt reduction lifts score resilience."
                ),
                estimated_monthly_impact=bundle.savings.monthly_savings_gap,
                estimated_annual_impact=_q(bundle.savings.monthly_savings_gap * Decimal("12")),
                urgency_signal=Decimal("0.70"),
                risk_signal=Decimal("0.65"),
                goal_alignment_signal=Decimal("0.85"),
                evidence_strength=Decimal("0.88"),
                recommendation_payload={
                    "health_score": bundle.health_score,
                    "tier": bundle.health_tier,
                },
                evidence_metadata={
                    "health_score": bundle.health_score,
                    "health_tier": bundle.health_tier,
                },
            )
        )

    return out

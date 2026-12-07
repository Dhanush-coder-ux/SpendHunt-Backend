"""Deterministic What-If Financial Simulation Engine supporting all 9 scenario types."""

from decimal import ROUND_CEILING, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.loans.emi_calculator import calculate_emi, simulate_prepayment
from app.modules.loans.service import LoanService
from app.modules.recommendations.exceptions import SimulationValidationError
from app.modules.recommendations.intelligence_engine import DeterministicIntelligenceEngine
from app.modules.recommendations.schemas import FinancialScenarioCreateRequest

_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100.00")


def _q(v: Decimal) -> Decimal:
    return v.quantize(MONEY_QUANTIZE)


class WhatIfSimulationEngine:
    """Executes reproducible Decimal scenario simulations anchored to user ledger state."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._intel = DeterministicIntelligenceEngine(session)
        self._loans = LoanService(session)

    async def run_simulation(
        self,
        *,
        user_id: UUID,
        payload: FinancialScenarioCreateRequest,
    ) -> tuple[dict[str, Any], UUID | None]:
        """Execute one of 9 deterministic what-if scenarios and return JSON-safe metrics."""
        bundle = await self._intel.build_bundle(user_id=user_id, currency=payload.currency)
        base_inc = bundle.spending.monthly_income
        base_exp = bundle.spending.monthly_total_spend
        base_sav = _q(base_inc - base_exp)
        liquid_cash = bundle.emergency_fund.liquid_emergency_balance

        sim_inc = base_inc
        sim_exp = base_exp
        debt_impact: dict[str, Any] = {}
        goal_impact: dict[str, Any] = {}
        warnings: list[str] = []
        assumptions: list[str] = [
            f"Baseline reflects trailing monthly {payload.currency} income ({base_inc}) and "
            f"expenses ({base_exp}).",
            f"Projection horizon: {payload.months_ahead} months.",
        ]

        st = payload.scenario_type
        delta = payload.amount_delta

        if st == "income_increase":
            sim_inc = _q(base_inc + delta)
            assumptions.append(f"Simulated monthly income increase of {payload.currency} {delta}.")
        elif st == "income_decrease":
            sim_inc = _q(max(_ZERO, base_inc - delta))
            assumptions.append(f"Simulated monthly income decrease of {payload.currency} {delta}.")
            if sim_inc < base_exp:
                warnings.append(
                    f"Projected expenses ({base_exp}) exceed reduced income ({sim_inc}); "
                    "liquid reserves would deplete without expense cuts."
                )
        elif st == "expense_increase":
            sim_exp = _q(base_exp + delta)
            assumptions.append(f"Simulated monthly expense increase of {payload.currency} {delta}.")
        elif st == "expense_decrease":
            sim_exp = _q(max(_ZERO, base_exp - delta))
            assumptions.append(
                f"Simulated monthly expense reduction of {payload.currency} {delta}."
            )
        elif st == "additional_savings":
            assumptions.append(
                f"Allocated {payload.currency} {delta}/month as dedicated savings contribution."
            )
            if delta > _ZERO and delta > max(_ZERO, base_sav):
                surplus_str = str(max(_ZERO, base_sav))
                warnings.append(
                    f"Additional savings ({delta}) exceeds current monthly surplus "
                    f"({surplus_str}); requires matching expense reduction."
                )
        elif st == "additional_debt_repayment":
            sim_exp = _q(base_exp + delta)
            assumptions.append(
                f"Applied {payload.currency} {delta}/month extra principal prepayment "
                "toward highest-rate loan."
            )
            loans, _ = await self._loans.list_loans(
                user_id=user_id, status="active", currency=payload.currency, page=1, page_size=20
            )
            active_loans = [ln for ln in loans if ln.outstanding_principal > _ZERO]
            if active_loans and delta > _ZERO:
                top_loan = max(active_loans, key=lambda ln: ln.annual_interest_rate)
                prep = simulate_prepayment(
                    principal_amount=top_loan.outstanding_principal,
                    annual_interest_rate=top_loan.annual_interest_rate,
                    tenure_months=top_loan.tenure_months,
                    extra_monthly_payment=delta,
                )
                debt_impact = {
                    "target_loan_name": top_loan.name,
                    "original_total_interest": str(prep.base_total_interest),
                    "new_total_interest": str(prep.simulated_total_interest),
                    "interest_saved": str(prep.interest_saved),
                    "months_saved": prep.months_saved,
                }
            else:
                warnings.append(
                    "No active debt with verified terms found for loan amortization simulation."
                )
        elif st == "major_purchase_affordability":
            if payload.purchase_price is None:
                raise SimulationValidationError(
                    "purchase_price is required for major_purchase_affordability simulation."
                )
            price = payload.purchase_price
            down = min(price, payload.down_payment)
            financed = _q(price - down)
            if down > liquid_cash:
                warnings.append(
                    f"Down payment ({down}) exceeds current liquid balance ({liquid_cash})."
                )
            new_emi = _ZERO
            if financed > _ZERO:
                new_emi = calculate_emi(
                    principal_amount=financed,
                    annual_interest_rate=payload.annual_interest_rate,
                    tenure_months=payload.loan_tenure_months,
                    interest_type="reducing_balance",
                )
            sim_exp = _q(base_exp + new_emi)
            post_liquid = _q(liquid_cash - down)
            essential = max(Decimal("1.00"), bundle.emergency_fund.monthly_essential_expenses)
            post_ef_months = _q(post_liquid / essential)
            affordable = post_liquid >= _ZERO and (sim_inc - sim_exp) >= _ZERO
            debt_impact = {
                "purchase_price": str(price),
                "down_payment": str(down),
                "financed_principal": str(financed),
                "estimated_monthly_emi": str(new_emi),
                "post_purchase_liquid_cash": str(post_liquid),
                "post_purchase_emergency_months": str(post_ef_months),
                "is_cashflow_affordable": affordable,
            }
            assumptions.append(
                f"Financed {payload.currency} {financed} over {payload.loan_tenure_months} months "
                f"at {payload.annual_interest_rate}% APR."
            )
        elif st == "goal_contribution_change":
            target_goal = (
                next((g for g in bundle.goals if g.goal_id == payload.target_goal_id), None)
                if payload.target_goal_id
                else (bundle.goals[0] if bundle.goals else None)
            )
            if target_goal is None:
                warnings.append("No active savings goal found; simulated cash impact only.")
            else:
                new_pace = _q(max(_ZERO, target_goal.current_pace_monthly + delta))
                new_months = (
                    int(
                        (target_goal.remaining_amount / new_pace).to_integral_value(
                            rounding=ROUND_CEILING
                        )
                    )
                    if new_pace > _ZERO
                    else None
                )
                months_faster = (
                    (target_goal.realistic_months - new_months)
                    if (target_goal.realistic_months is not None and new_months is not None)
                    else None
                )
                goal_impact = {
                    "goal_id": str(target_goal.goal_id),
                    "goal_name": target_goal.name,
                    "baseline_months": target_goal.realistic_months,
                    "projected_months": new_months,
                    "months_saved": months_faster,
                    "new_monthly_contribution": str(new_pace),
                }
        elif st == "emergency_fund_contribution_change":
            ef = bundle.emergency_fund
            new_ef_pace = _q(max(_ZERO, ef.recommended_monthly_contribution + delta))
            months_to_target = (
                0
                if ef.shortfall_amount <= _ZERO
                else (
                    int(
                        (ef.shortfall_amount / new_ef_pace).to_integral_value(
                            rounding=ROUND_CEILING
                        )
                    )
                    if new_ef_pace > _ZERO
                    else None
                )
            )
            goal_impact = {
                "emergency_shortfall": str(ef.shortfall_amount),
                "new_monthly_contribution": str(new_ef_pace),
                "projected_months_to_target": months_to_target,
            }

        sim_sav = _q(sim_inc - sim_exp)
        monthly_cf_impact = _q(sim_sav - base_sav)
        horizon = Decimal(payload.months_ahead)
        proj_cum_savings = _q(sim_sav * horizon)
        base_cum_savings = _q(base_sav * horizon)

        # Optional hypothetical investment return compounding (explicitly non-guaranteed!)
        assumed_investment_value: Decimal | None = None
        if payload.assumed_annual_return_percent is not None:
            r_m = payload.assumed_annual_return_percent / Decimal("1200.00")
            contrib = max(_ZERO, sim_sav if st != "additional_savings" else delta)
            bal = _ZERO
            for _ in range(payload.months_ahead):
                bal = (bal + contrib) * (Decimal("1.00") + r_m)
            assumed_investment_value = _q(bal)
            assumptions.append(
                f"Applied HYPOTHETICAL non-guaranteed return of "
                f"{payload.assumed_annual_return_percent}% p.a. over {payload.months_ahead} months."
            )
            warnings.append(
                "Market returns shown are strictly hypothetical illustrations "
                "and are NOT guaranteed."
            )

        warnings.append(
            "Simulation outputs are deterministic projections from current verified balances "
            "and do not modify ledger accounts."
        )

        result = {
            "baseline_position": {
                "monthly_income": str(base_inc),
                "monthly_expenses": str(base_exp),
                "monthly_savings": str(base_sav),
                "liquid_cash_balance": str(liquid_cash),
                "cumulative_savings_over_horizon": str(base_cum_savings),
            },
            "projected_position": {
                "monthly_income": str(sim_inc),
                "monthly_expenses": str(sim_exp),
                "monthly_savings": str(sim_sav),
                "cumulative_savings_over_horizon": str(proj_cum_savings),
                "assumed_hypothetical_corpus": (
                    str(assumed_investment_value) if assumed_investment_value is not None else None
                ),
            },
            "monthly_cashflow_impact": str(monthly_cf_impact),
            "savings_impact_over_horizon": str(_q(proj_cum_savings - base_cum_savings)),
            "debt_impact": debt_impact,
            "goal_completion_impact": goal_impact,
            "assumptions": assumptions,
            "warnings_and_limitations": warnings,
        }
        return result, bundle.snapshot_id

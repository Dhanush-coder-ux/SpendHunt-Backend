"""Read-only, user-scoped LangChain StructuredTools for M8 intelligence & simulations."""

import asyncio
import re
from decimal import Decimal
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.core.ai.exceptions import AITimeoutError
from app.modules.ai_agents.tools.financial_tools import FinancialToolContext
from app.modules.recommendations.intelligence_engine import DeterministicIntelligenceEngine
from app.modules.recommendations.repository import RecommendationRepository
from app.modules.recommendations.schemas import (
    FinancialScenarioCreateRequest,
    ScenarioTypeLiteral,
)
from app.modules.recommendations.simulation import WhatIfSimulationEngine


class _CurrencyArgs(BaseModel):
    currency: str = Field(default="INR", min_length=3, max_length=3)


class _SimulateArgs(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=1000)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    months_ahead: int = Field(default=12, ge=1, le=60)


def _infer_scenario_from_prompt(
    *, prompt: str, currency: str, months_ahead: int
) -> FinancialScenarioCreateRequest:
    lower = prompt.lower()
    m = re.search(r"(\d[\d,]*(?:\.\d{1,2})?)", prompt)
    amt = Decimal(m.group(1).replace(",", "")) if m else Decimal("5000.00")

    scenario_type: ScenarioTypeLiteral = "additional_savings"
    purchase_price: Decimal | None = None
    if any(k in lower for k in ("income decrease", "salary cut", "pay cut", "lose", "less income")):
        scenario_type = "income_decrease"
    elif any(k in lower for k in ("income increase", "raise", "bonus", "extra income")):
        scenario_type = "income_increase"
    elif any(k in lower for k in ("afford", "buy", "purchase", "car", "laptop", "phone")):
        scenario_type = "major_purchase_affordability"
        purchase_price = max(amt, Decimal("1000.00"))
    elif any(k in lower for k in ("debt", "loan", "emi", "prepay")):
        scenario_type = "additional_debt_repayment"
    elif any(k in lower for k in ("reduce expense", "cut expense", "spend less")):
        scenario_type = "expense_decrease"
    elif any(k in lower for k in ("expense increase", "rent hike", "more expense")):
        scenario_type = "expense_increase"
    elif any(k in lower for k in ("emergency", "reserve")):
        scenario_type = "emergency_fund_contribution_change"

    return FinancialScenarioCreateRequest(
        scenario_name="Interactive Advisor What-If Simulation",
        scenario_type=scenario_type,
        currency=currency,
        months_ahead=months_ahead,
        amount_delta=amt,
        purchase_price=purchase_price,
    )


def build_m8_tools(ctx: FinancialToolContext) -> list[StructuredTool]:
    """Build read-only M8 intelligence, recommendation & simulation StructuredTools."""

    async def _timed(name: str, coro: Any) -> dict[str, Any]:
        try:
            res = await asyncio.wait_for(coro, timeout=ctx.timeout_seconds)
            return res  # type: ignore[no-any-return]
        except TimeoutError as exc:
            raise AITimeoutError(f"M8 tool '{name}' timed out.") from exc

    async def _get_personalized_recommendations(
        currency: str = ctx.default_currency,
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            repo = RecommendationRepository(ctx.session)
            recs = await repo.list_active_recommendations(
                user_id=ctx.user_id, currency=currency, limit=6
            )
            bundle = await DeterministicIntelligenceEngine(ctx.session).build_bundle(
                user_id=ctx.user_id, currency=currency
            )
            return {
                "currency": currency,
                "active_recommendations": [
                    {
                        "id": str(r.id),
                        "category": r.category,
                        "priority": r.priority,
                        "title": r.title,
                        "description": r.description,
                        "estimated_monthly_impact": str(r.estimated_monthly_impact),
                    }
                    for r in recs
                ],
                "emergency_coverage_percent": str(bundle.emergency_fund.coverage_percentage),
                "emergency_required": str(bundle.emergency_fund.required_emergency_fund),
                "savings_rate_percent": str(bundle.savings.current_savings_rate_percent),
                "health_score": bundle.health_score,
            }

        return await _timed("get_personalized_recommendations", _op())

    async def _get_spending_behavior_intelligence(
        currency: str = ctx.default_currency,
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            bundle = await DeterministicIntelligenceEngine(ctx.session).build_bundle(
                user_id=ctx.user_id, currency=currency
            )
            return bundle.spending.model_dump(mode="json")

        return await _timed("get_spending_behavior_intelligence", _op())

    async def _get_savings_and_emergency_intelligence(
        currency: str = ctx.default_currency,
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            bundle = await DeterministicIntelligenceEngine(ctx.session).build_bundle(
                user_id=ctx.user_id, currency=currency
            )
            return {
                "savings": bundle.savings.model_dump(mode="json"),
                "emergency_fund": bundle.emergency_fund.model_dump(mode="json"),
                "goals": [g.model_dump(mode="json") for g in bundle.goals],
            }

        return await _timed("get_savings_and_emergency_intelligence", _op())

    async def _get_debt_optimization_comparison(
        currency: str = ctx.default_currency,
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            bundle = await DeterministicIntelligenceEngine(ctx.session).build_bundle(
                user_id=ctx.user_id, currency=currency
            )
            return bundle.debt.model_dump(mode="json")

        return await _timed("get_debt_optimization_comparison", _op())

    async def _simulate_what_if_scenario(
        prompt: str,
        currency: str = ctx.default_currency,
        months_ahead: int = 12,
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            req = _infer_scenario_from_prompt(
                prompt=prompt, currency=currency, months_ahead=months_ahead
            )
            result, _snap = await WhatIfSimulationEngine(ctx.session).run_simulation(
                user_id=ctx.user_id, payload=req
            )
            return {
                "scenario_type": req.scenario_type,
                "currency": currency,
                "months_ahead": months_ahead,
                "simulation": result,
            }

        return await _timed("simulate_what_if_scenario", _op())

    return [
        StructuredTool.from_function(
            coroutine=_get_personalized_recommendations,
            name="get_personalized_recommendations",
            description="Get prioritized personalized recommendations and intelligence overview.",
            args_schema=_CurrencyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_spending_behavior_intelligence,
            name="get_spending_behavior_intelligence",
            description="Analyze daily/weekly/monthly spend burn, trends, and category spikes.",
            args_schema=_CurrencyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_savings_and_emergency_intelligence,
            name="get_savings_and_emergency_intelligence",
            description="Analyze savings capacity, liquid emergency reserve coverage & goal ETAs.",
            args_schema=_CurrencyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_debt_optimization_comparison,
            name="get_debt_optimization_comparison",
            description="Compare Debt Avalanche vs Debt Snowball and EMI-to-income ratio.",
            args_schema=_CurrencyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_simulate_what_if_scenario,
            name="simulate_what_if_scenario",
            description=(
                "Run deterministic read-only what-if income, expense, purchase & debt scenarios."
            ),
            args_schema=_SimulateArgs,
        ),
    ]

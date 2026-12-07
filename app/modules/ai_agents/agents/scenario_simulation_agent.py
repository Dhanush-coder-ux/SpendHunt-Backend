"""Scenario Simulation Agent running deterministic read-only what-if models."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    sim_wrap = results.get("simulate_what_if_scenario", {})
    sim = sim_wrap.get("simulation", {})
    proj = sim.get("projected_position", {})
    cf_imp = sim.get("monthly_cashflow_impact", "0.00")
    s_type = sim_wrap.get("scenario_type", "scenario")
    msg = (
        f"Deterministic '{s_type}' simulation ({currency}): projected monthly savings "
        f"{proj.get('monthly_savings', '0.00')} (monthly cash-flow impact: {cf_imp}). "
        "Note: simulation projections do not alter account balances."
    )
    return (
        msg,
        sim_wrap,
        ["recommendations.what_if_simulation"],
    )


async def run_scenario_simulation_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    return await execute_agent_with_tools(
        state=state,
        agent_name="scenario_simulation_agent",
        tool_calls=[
            (
                "simulate_what_if_scenario",
                {"prompt": state["user_message"], "currency": currency, "months_ahead": 12},
            ),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Save this scenario in Simulator",
            "Analyze my financial health",
            "What action should I prioritize this week?",
        ],
    )

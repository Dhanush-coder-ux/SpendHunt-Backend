"""Financial Advisor Agent synthesizing personalized recommendations and priorities."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    rec_data = results.get("get_personalized_recommendations", {})
    sav_data = results.get("get_savings_and_emergency_intelligence", {})
    recs = rec_data.get("active_recommendations", [])
    ef = sav_data.get("emergency_fund", {})
    sv = sav_data.get("savings", {})

    if recs:
        top = recs[0]
        msg = (
            f"Top priority ({top.get('priority', 'medium').upper()}): {top.get('title')}. "
            f"{top.get('description')} "
        )
    else:
        msg = (
            f"Current savings rate is {sv.get('current_savings_rate_percent', '0.00')}% "
            f"with {ef.get('coverage_percentage', '0.00')}% emergency fund coverage ({currency})."
        )
    return (
        msg.strip(),
        {"recommendations": recs, "savings_and_emergency": sav_data},
        ["recommendations.engine", "intelligence.savings_emergency"],
    )


async def run_financial_advisor_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    return await execute_agent_with_tools(
        state=state,
        agent_name="financial_advisor_agent",
        tool_calls=[
            ("get_personalized_recommendations", {"currency": currency}),
            ("get_savings_and_emergency_intelligence", {"currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Simulate cutting top expenses by 15%",
            "Compare Debt Avalanche vs Snowball",
            "Create an action plan",
        ],
    )

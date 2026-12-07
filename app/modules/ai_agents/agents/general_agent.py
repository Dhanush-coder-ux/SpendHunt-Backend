"""General Financial Agent providing grounded high-level overview and insights."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    ov = results.get("get_financial_overview", {})
    insights = results.get("get_financial_insights", {}).get("insights", [])
    nw = ov.get("net_worth", "0.00")
    inc = ov.get("total_income", "0.00")
    exp = ov.get("total_expenses", "0.00")
    net_cf = ov.get("net_cash_flow", "0.00")

    msg = (
        f"Here is your {currency} financial snapshot: Net Worth {nw}, monthly income {inc}, "
        f"expenses {exp}, and net cash flow {net_cf}. Active rule-based insights: {len(insights)}."
    )
    return (
        msg,
        {
            "currency": currency,
            "net_worth": nw,
            "total_income": inc,
            "total_expenses": exp,
            "net_cash_flow": net_cf,
            "insights_count": len(insights),
        },
        ["analytics.overview", "insights.list"],
    )


async def run_general_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    return await execute_agent_with_tools(
        state=state,
        agent_name="general_agent",
        tool_calls=[
            ("get_financial_overview", {"period": "monthly", "currency": currency}),
            ("get_financial_insights", {"currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Analyse my spending",
            "Analyse my financial health",
            "Predict my monthly expenses",
        ],
    )

"""Investment Agent analyzing holdings, cost basis, allocation, and valuation disclaimers."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool

_RISK_NOTE = (
    "Note: Investment figures reflect recorded holdings and historical/user-provided valuations; "
    "future returns are subject to market risk and are never guaranteed."
)


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    inv_bundle = results.get("get_investment_portfolio", {})
    port = inv_bundle.get("portfolio", {})
    nw = results.get("get_net_worth", {})

    invested = port.get("total_invested", "0.00")
    current = port.get("total_current_value", "0.00")
    unrealized = port.get("total_unrealized_pnl", "0.00")
    realized = port.get("total_realized_pnl", "0.00")
    net_worth = nw.get("net_worth", "0.00")

    msg = (
        f"Your active portfolio cost basis is {invested} {currency} with recorded value "
        f"{current} {currency} (unrealized P&L: {unrealized} {currency}, "
        f"realized: {realized} {currency}). Total Net Worth is {net_worth} {currency}. "
        f"{_RISK_NOTE}"
    )
    return (
        msg,
        {
            "currency": currency,
            "total_invested": invested,
            "total_current_value": current,
            "total_unrealized_pnl": unrealized,
            "total_realized_pnl": realized,
            "net_worth": net_worth,
        },
        ["investments.portfolio", "analytics.net_worth"],
    )


async def run_investment_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    res = await execute_agent_with_tools(
        state=state,
        agent_name="investment_agent",
        tool_calls=[
            ("get_investment_portfolio", {"currency": currency}),
            ("get_net_worth", {"currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Review asset allocation",
            "Check net worth breakdown",
        ],
    )
    if "guaranteed" in res.get("response", "").lower():
        res["response"] = f"{res['response']} {_RISK_NOTE}"
    return res

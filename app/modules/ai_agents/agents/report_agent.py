"""Financial Report Agent summarizing generated reports, net worth, and performance."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    reps = results.get("get_financial_reports", {})
    ov = results.get("get_financial_overview", {})
    total_reports = reps.get("total_reports", 0)
    nw = ov.get("net_worth", "0.00")
    inc = ov.get("total_income", "0.00")
    exp = ov.get("total_expenses", "0.00")

    msg = (
        f"You have {total_reports} saved financial report(s). Current overview shows "
        f"income {inc} {currency}, expenses {exp} {currency}, and Net Worth {nw} {currency}. "
        "You can generate PDF or CSV reports anytime via /api/v1/reports."
    )
    return (
        msg,
        {
            "currency": currency,
            "total_reports": total_reports,
            "net_worth": nw,
            "total_income": inc,
            "total_expenses": exp,
        },
        ["reports.list", "analytics.overview"],
    )


async def run_report_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    return await execute_agent_with_tools(
        state=state,
        agent_name="report_agent",
        tool_calls=[
            ("get_financial_reports", {"limit": 5}),
            ("get_financial_overview", {"period": "monthly", "currency": currency}),
            ("get_net_worth", {"currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Generate monthly PDF financial report",
            "Export CSV category summary",
        ],
    )

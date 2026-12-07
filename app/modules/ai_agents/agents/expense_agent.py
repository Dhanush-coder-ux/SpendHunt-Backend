"""Expense Intelligence Agent analyzing category spend, merchants, trends, and anomalies."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    spending = results.get("get_spending_analysis", {})
    cats = results.get("get_spending_by_category", {})
    total = spending.get("total_spent", "0.00")
    prev = spending.get("previous_period_spent", "0.00")
    delta_pct = spending.get("period_change_percent")
    top_cats = cats.get("items", [])[:3]
    anomalies = spending.get("anomalies", {}).get("anomalies", [])

    parts = [
        f"Your total posted expenses for the current period are {total} {currency} "
        f"(previous period: {prev} {currency})."
    ]
    if delta_pct is not None:
        parts.append(f"Period-over-period change: {delta_pct}%.")
    if top_cats:
        summary = ", ".join(
            f"{c['category_name']} ({c['total_amount']} {currency})" for c in top_cats
        )
        parts.append(f"Top categories: {summary}.")
    if anomalies:
        parts.append(f"Detected {len(anomalies)} unusual expense(s) relative to your baseline.")

    data = {
        "period": "monthly",
        "currency": currency,
        "current_total": total,
        "previous_total": prev,
        "change_percent": delta_pct,
        "top_categories": top_cats,
        "anomalies_count": len(anomalies),
    }
    return " ".join(parts), data, ["analytics.spending", "analytics.spending.categories"]


async def run_expense_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    return await execute_agent_with_tools(
        state=state,
        agent_name="expense_agent",
        tool_calls=[
            ("get_spending_analysis", {"period": "monthly", "currency": currency}),
            ("get_spending_by_category", {"period": "monthly", "currency": currency}),
            (
                "get_spending_trends",
                {"period": "monthly", "granularity": "daily", "currency": currency},
            ),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "View category breakdown",
            "Check unusual spending anomalies",
            "Compare against active budgets",
        ],
    )

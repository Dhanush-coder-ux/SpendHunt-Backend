"""Budget Agent explaining utilization, threshold alerts, and read-only proposals."""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.router_agent import detect_read_only_proposal_intent
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    budgets = results.get("get_budget_status", {})
    active = budgets.get("active_budgets_count", 0)
    spent = budgets.get("deduplicated_total_spent", "0.00")
    limit_amt = budgets.get("total_budgeted_amount", "0.00")
    util = budgets.get("overall_utilization_percent", "0.00")
    exceeded = budgets.get("exceeded_count", 0)

    if active == 0:
        msg = f"You have no active {currency} budgets configured yet."
    else:
        msg = (
            f"Across {active} active budget(s), you have spent {spent} of {limit_amt} {currency} "
            f"({util}% utilized). Exceeded budgets: {exceeded}."
        )
    data = {
        "currency": currency,
        "active_budgets_count": active,
        "deduplicated_total_spent": spent,
        "total_budgeted_amount": limit_amt,
        "overall_utilization_percent": util,
        "exceeded_count": exceeded,
    }
    return msg, data, ["budgets.overview"]


async def run_budget_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    proposal_hint = detect_read_only_proposal_intent(state["user_message"])
    proposed_spec: dict[str, Any] | None = None
    if proposal_hint and proposal_hint.get("action_type") == "create_budget":
        now = datetime.now(UTC)
        amt = str(proposal_hint["amount"])
        proposed_spec = {
            "action_type": "create_budget",
            "title": f"Create Monthly Budget ({amt} {currency})",
            "description": (f"Proposed budget creation of {amt} {currency} awaiting confirmation."),
            "payload_json": {
                "name": "AI Proposed Monthly Budget",
                "total_amount": amt,
                "currency": currency,
                "budget_type": "monthly",
                "start_date": now.replace(
                    day=1, hour=0, minute=0, second=0, microsecond=0
                ).isoformat(),
                "end_date": (now + timedelta(days=30)).isoformat(),
                "alert_threshold": "0.80",
            },
        }

    result = await execute_agent_with_tools(
        state=state,
        agent_name="budget_agent",
        tool_calls=[
            ("get_budget_status", {"currency": currency}),
            ("get_spending_by_category", {"period": "monthly", "currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Review categories near threshold",
            "Create or adjust a monthly budget",
        ],
        proposed_action_spec=proposed_spec,
    )
    if proposed_spec is not None and "approve" not in result.get("response", "").lower():
        result["response"] = (
            f"{result['response']} I have prepared a budget proposal "
            "awaiting your explicit approval."
        )
    return result

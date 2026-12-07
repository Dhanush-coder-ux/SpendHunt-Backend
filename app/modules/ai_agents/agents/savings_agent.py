"""Savings Agent analyzing goals, remaining targets, monthly cash flow, and proposals."""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.router_agent import detect_read_only_proposal_intent
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    savings = results.get("get_savings_goals", {})
    cf = results.get("get_cashflow", {}).get("current", {})
    total_goals = savings.get("total_goals", 0)
    saved = savings.get("total_saved_amount", "0.00")
    target = savings.get("total_target_amount", "0.00")
    pct = savings.get("overall_progress_percentage", "0.00")
    net_cf = cf.get("net_cash_flow", "0.00")

    msg = (
        f"You have {total_goals} savings goal(s) with {saved} saved out of {target} {currency} "
        f"({pct}% complete). Current period net cash flow is {net_cf} {currency}."
    )
    return (
        msg,
        {
            "currency": currency,
            "total_goals": total_goals,
            "total_saved_amount": saved,
            "total_target_amount": target,
            "overall_progress_percentage": pct,
            "net_cash_flow": net_cf,
        },
        ["savings.overview", "analytics.cashflow"],
    )


async def run_savings_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    proposal_hint = detect_read_only_proposal_intent(state["user_message"])
    proposed_spec: dict[str, Any] | None = None
    if proposal_hint and proposal_hint.get("action_type") == "create_savings_goal":
        now = datetime.now(UTC)
        amt = str(proposal_hint["amount"])
        proposed_spec = {
            "action_type": "create_savings_goal",
            "title": f"Create Savings Goal ({amt} {currency})",
            "description": f"Proposed savings target of {amt} {currency} awaiting confirmation.",
            "payload_json": {
                "name": "AI Proposed Savings Goal",
                "target_amount": amt,
                "currency": currency,
                "target_date": (now + timedelta(days=180)).isoformat(),
                "category": "General",
            },
        }

    result = await execute_agent_with_tools(
        state=state,
        agent_name="savings_agent",
        tool_calls=[
            ("get_savings_goals", {"currency": currency}),
            ("get_cashflow", {"period": "monthly", "currency": currency}),
            ("get_financial_forecast", {"months_ahead": 3, "currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Simulate higher monthly contributions",
            "Check goal completion forecast",
        ],
        proposed_action_spec=proposed_spec,
    )
    if proposed_spec is not None and "approve" not in result.get("response", "").lower():
        result["response"] = (
            f"{result['response']} I prepared a savings goal proposal awaiting your approval."
        )
    return result

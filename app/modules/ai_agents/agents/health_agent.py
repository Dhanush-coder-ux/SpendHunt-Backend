"""Financial Health Agent explaining the 5-pillar wellness score transparently."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool

_HEALTH_NOTE = (
    "Disclaimer: This financial health score is an informational personal wellness metric "
    "and is NOT a credit score or regulated financial assessment."
)


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    health = results.get("get_financial_health", {})
    status = health.get("status", "insufficient_data")
    score = health.get("overall_score")
    tier = health.get("tier", "insufficient_data")

    if status == "insufficient_data":
        reasons_list = health.get("missing_data_reasons", [])
        reason_bullets = (
            "\n".join(f"- {r}" for r in reasons_list)
            if reasons_list
            else "- At least 3 posted income or expense transactions are required."
        )
        msg = (
            "### Financial Health Score Not Available Yet\n\n"
            "Your 0–100 financial health score cannot be calculated yet because more verified "
            "account activity is needed:\n\n"
            f"{reason_bullets}\n\n"
            "**How to unlock your score:**\n"
            "- Add or connect an active financial account.\n"
            "- Record at least 3 posted income or expense transactions so FinPilot can evaluate "
            "your savings rate, emergency runway, debt-to-income ratio, budget discipline, and "
            "spending consistency.\n\n"
            "---\n\n"
            f"### Important Disclaimer\n{_HEALTH_NOTE}"
        )
    else:
        friendly_tier = str(tier).replace("_", " ").title()
        msg = (
            f"### Financial Health Overview\n\n"
            f"- **Health Score:** {score}/100 ({friendly_tier})\n"
            f"- **Currency Basis:** {currency}\n\n"
            "---\n\n"
            f"### Important Disclaimer\n{_HEALTH_NOTE}"
        )
    return (
        msg,
        {
            "currency": currency,
            "status": status,
            "overall_score": score,
            "tier": tier,
            "components": health.get("components", []),
        },
        ["analytics.financial_health"],
    )


async def run_health_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    res = await execute_agent_with_tools(
        state=state,
        agent_name="health_agent",
        tool_calls=[
            ("get_financial_health", {"currency": currency}),
            ("get_financial_overview", {"period": "monthly", "currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "View emergency fund coverage",
            "Inspect debt-to-income pillar",
        ],
    )
    if "not a credit score" not in res.get("response", "").lower():
        res["response"] = f"{res['response']}\n\n---\n\n### Important Disclaimer\n{_HEALTH_NOTE}"
    return res

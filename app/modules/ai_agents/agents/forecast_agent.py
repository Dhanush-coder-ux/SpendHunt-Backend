"""Forecasting Agent presenting deterministic cash flow, expense, and savings forecasts."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool

_FORECAST_NOTE = (
    "Forecasts are statistical estimates built from observed history and scheduled obligations; "
    "future outcomes are not guaranteed."
)


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    fc = results.get("get_financial_forecast", {})
    status = fc.get("status", "insufficient_data")
    conf = fc.get("confidence", "none")
    inc = fc.get("projected_monthly_income", "0.00")
    exp = fc.get("projected_monthly_expenses", "0.00")
    sav = fc.get("projected_monthly_savings", "0.00")
    obs = fc.get("observations_months", 0)

    if status == "insufficient_data":
        msg = (
            "### Cash-Flow Forecast Not Available Yet\n\n"
            "FinPilot needs at least one active month of posted income or expense transactions "
            "before projecting future monthly cash flow.\n\n"
            f"- **Scheduled Recurring Obligations Baseline:** {exp} {currency}/month\n\n"
            "**Next Steps:**\n"
            "- Record income or expense transactions so statistical monthly trends "
            "can be modeled.\n\n"
            "---\n\n"
            f"### Important Disclaimer\n{_FORECAST_NOTE}"
        )
    else:
        msg = (
            f"### Cash-Flow Forecast ({obs} Month(s) Observed)\n\n"
            f"- **Estimated Monthly Income:** {inc} {currency}\n"
            f"- **Estimated Monthly Expenses:** {exp} {currency}\n"
            f"- **Expected Monthly Surplus:** {sav} {currency}\n"
            f"- **Confidence Level:** {str(conf).replace('_', ' ').title()}\n\n"
            "---\n\n"
            f"### Important Disclaimer\n{_FORECAST_NOTE}"
        )
    return (
        msg,
        {
            "currency": currency,
            "status": status,
            "confidence": conf,
            "projected_monthly_income": inc,
            "projected_monthly_expenses": exp,
            "projected_monthly_savings": sav,
            "upcoming_recurring_obligations_monthly": fc.get(
                "upcoming_recurring_obligations_monthly", "0.00"
            ),
        },
        ["analytics.forecast", "analytics.cashflow"],
    )


async def run_forecast_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    return await execute_agent_with_tools(
        state=state,
        agent_name="forecast_agent",
        tool_calls=[
            ("get_financial_forecast", {"months_ahead": 3, "currency": currency}),
            ("get_savings_goals", {"currency": currency}),
            ("get_upcoming_emis", {"days_ahead": 30, "currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Simulate 15% expense reduction scenario",
            "View savings goal ETA forecast",
        ],
    )

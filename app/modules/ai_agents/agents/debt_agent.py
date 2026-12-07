"""Debt and Loan Agent analyzing outstanding principal, EMIs, and upcoming installments."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    loan_data = results.get("get_loan_summary", {})
    ov = loan_data.get("overview", {})
    upcoming = results.get("get_upcoming_emis", {})

    active_cnt = ov.get("active_loans_count", 0)
    out_prin = ov.get("total_outstanding_principal", "0.00")
    monthly_emi = ov.get("total_monthly_emi", "0.00")
    overdue_cnt = ov.get("overdue_installments_count", 0)
    up_30d = upcoming.get("total_upcoming_obligations", "0.00")

    msg = (
        f"You have {active_cnt} active loan(s) with {out_prin} {currency} remaining principal "
        f"and monthly EMI of {monthly_emi} {currency} ({overdue_cnt} overdue installment(s)). "
        f"Upcoming 30-day scheduled obligations total {up_30d} {currency}."
    )
    return (
        msg,
        {
            "currency": currency,
            "active_loans_count": active_cnt,
            "total_outstanding_principal": out_prin,
            "total_monthly_emi": monthly_emi,
            "overdue_installments_count": overdue_cnt,
            "upcoming_30d_obligations": up_30d,
        },
        ["loans.overview", "analytics.cashflow.upcoming"],
    )


async def run_debt_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    return await execute_agent_with_tools(
        state=state,
        agent_name="debt_agent",
        tool_calls=[
            ("get_loan_summary", {"currency": currency}),
            ("get_upcoming_emis", {"days_ahead": 30, "currency": currency}),
            ("get_cashflow", {"period": "monthly", "currency": currency}),
        ],
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Simulate EMI prepayment savings",
            "Check upcoming repayment due dates",
        ],
    )

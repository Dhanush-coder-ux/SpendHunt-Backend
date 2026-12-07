"""Strict agent-to-tool allowlist enforcing least privilege across specialized agents."""

from app.core.exceptions import AuthorizationError
from app.modules.ai_agents.tools.financial_tools import StructuredTool

AGENT_TOOL_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "expense_agent": (
        "get_spending_analysis",
        "get_spending_by_category",
        "get_spending_trends",
        "get_financial_insights",
        "get_spending_behavior_intelligence",
    ),
    "budget_agent": (
        "get_budget_status",
        "get_spending_by_category",
        "get_financial_overview",
    ),
    "savings_agent": (
        "get_savings_goals",
        "get_cashflow",
        "get_financial_forecast",
        "get_savings_and_emergency_intelligence",
    ),
    "investment_agent": (
        "get_investment_portfolio",
        "get_net_worth",
    ),
    "debt_agent": (
        "get_loan_summary",
        "get_upcoming_emis",
        "get_cashflow",
        "get_debt_optimization_comparison",
    ),
    "health_agent": (
        "get_financial_health",
        "get_financial_overview",
    ),
    "forecast_agent": (
        "get_financial_forecast",
        "get_cashflow",
        "get_savings_goals",
        "get_upcoming_emis",
    ),
    "report_agent": (
        "get_financial_reports",
        "get_financial_overview",
        "get_net_worth",
        "get_cashflow",
    ),
    "general_agent": (
        "get_financial_overview",
        "get_financial_insights",
    ),
    "knowledge_agent": (
        "search_shared_financial_knowledge",
        "get_financial_overview",
        "get_investment_portfolio",
    ),
    "document_agent": (
        "search_user_documents",
        "get_spending_by_category",
    ),
    "financial_advisor_agent": (
        "get_personalized_recommendations",
        "get_savings_and_emergency_intelligence",
        "get_spending_behavior_intelligence",
        "get_debt_optimization_comparison",
        "search_shared_financial_knowledge",
    ),
    "scenario_simulation_agent": (
        "simulate_what_if_scenario",
        "get_savings_and_emergency_intelligence",
        "get_debt_optimization_comparison",
    ),
}


def get_allowed_tools_for_agent(
    *,
    agent_name: str,
    all_tools: dict[str, StructuredTool],
) -> list[StructuredTool]:
    """Return ONLY allowlisted read-only tools for the specified agent."""
    allowed_names = AGENT_TOOL_ALLOWLIST.get(agent_name, ())
    return [all_tools[name] for name in allowed_names if name in all_tools]


async def execute_allowlisted_tool(
    *,
    agent_name: str,
    tool_name: str,
    tool_args: dict[str, object],
    all_tools: dict[str, StructuredTool],
) -> dict[str, object]:
    """Invoke a tool ONLY if authorized in AGENT_TOOL_ALLOWLIST for `agent_name`."""
    allowed = AGENT_TOOL_ALLOWLIST.get(agent_name, ())
    if tool_name not in allowed or tool_name not in all_tools:
        raise AuthorizationError(
            f"Agent '{agent_name}' is not authorized to execute tool '{tool_name}'."
        )
    tool = all_tools[tool_name]
    result = await tool.ainvoke(tool_args)
    return result  # type: ignore[no-any-return]

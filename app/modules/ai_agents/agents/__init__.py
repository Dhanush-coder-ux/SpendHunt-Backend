"""Specialized FinPilot LangGraph domain agents."""

from app.modules.ai_agents.agents.budget_agent import run_budget_agent
from app.modules.ai_agents.agents.debt_agent import run_debt_agent
from app.modules.ai_agents.agents.document_agent import run_document_agent
from app.modules.ai_agents.agents.expense_agent import run_expense_agent
from app.modules.ai_agents.agents.financial_advisor_agent import run_financial_advisor_agent
from app.modules.ai_agents.agents.forecast_agent import run_forecast_agent
from app.modules.ai_agents.agents.general_agent import run_general_agent
from app.modules.ai_agents.agents.health_agent import run_health_agent
from app.modules.ai_agents.agents.investment_agent import run_investment_agent
from app.modules.ai_agents.agents.knowledge_agent import run_knowledge_agent
from app.modules.ai_agents.agents.report_agent import run_report_agent
from app.modules.ai_agents.agents.savings_agent import run_savings_agent
from app.modules.ai_agents.agents.scenario_simulation_agent import run_scenario_simulation_agent

__all__ = [
    "run_budget_agent",
    "run_debt_agent",
    "run_document_agent",
    "run_expense_agent",
    "run_financial_advisor_agent",
    "run_forecast_agent",
    "run_general_agent",
    "run_health_agent",
    "run_investment_agent",
    "run_knowledge_agent",
    "run_report_agent",
    "run_savings_agent",
    "run_scenario_simulation_agent",
]

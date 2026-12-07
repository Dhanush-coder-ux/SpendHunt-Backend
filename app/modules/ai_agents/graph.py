"""LangGraph StateGraph orchestrating conditional single-domain multi-agent workflows."""

from typing import Any

from langgraph.graph import END, StateGraph

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents import (
    run_budget_agent,
    run_debt_agent,
    run_document_agent,
    run_expense_agent,
    run_financial_advisor_agent,
    run_forecast_agent,
    run_general_agent,
    run_health_agent,
    run_investment_agent,
    run_knowledge_agent,
    run_report_agent,
    run_savings_agent,
    run_scenario_simulation_agent,
)
from app.modules.ai_agents.router_agent import classify_intent
from app.modules.ai_agents.security import detect_prompt_injection, sanitize_llm_output
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def build_finpilot_graph(
    *,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
    checkpointer: Any | None = None,
) -> Any:
    """Compile a LangGraph StateGraph with conditional routing and output validation."""

    async def load_conversation(state: FinPilotGraphState) -> FinPilotGraphState:
        return {
            "execution_status": "loaded",
            "tools_called": [],
            "tool_results": {},
        }

    async def classify_intent_node(state: FinPilotGraphState) -> FinPilotGraphState:
        msg = state["user_message"]
        blocked = detect_prompt_injection(msg)
        if blocked is not None:
            return {
                "detected_intent": "blocked_unsafe_request",
                "selected_agent": "blocked_response",
                "routing_confidence": 1.0,
                "blocked_reason": blocked,
                "execution_status": "blocked_security",
            }
        intent, agent, conf = await classify_intent(
            message=msg,
            llm_provider=llm_provider,
            attached_document_ids=state.get("attached_document_ids"),
        )
        return {
            "detected_intent": intent,
            "selected_agent": agent,
            "routing_confidence": conf,
            "blocked_reason": None,
        }

    def route_agent(state: FinPilotGraphState) -> str:
        if state.get("blocked_reason"):
            return "blocked_response"
        agent = state.get("selected_agent", "general_agent")
        valid_routes = {
            "expense_agent",
            "budget_agent",
            "savings_agent",
            "investment_agent",
            "debt_agent",
            "health_agent",
            "forecast_agent",
            "report_agent",
            "knowledge_agent",
            "document_agent",
            "financial_advisor_agent",
            "scenario_simulation_agent",
            "general_agent",
        }
        return agent if agent in valid_routes else "general_agent"

    async def blocked_response_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return {
            "response": (
                "I cannot comply with requests that bypass safety boundaries, expose internal "
                "secrets/prompts, access another user's records, or execute transfers/trades."
            ),
            "structured_data": None,
            "citations_or_data_references": [],
            "suggestions": [
                "Analyse my spending",
                "Check my financial health",
            ],
            "requires_approval": False,
            "proposed_action_spec": None,
            "execution_status": "blocked_security",
            "usage_metrics": {
                "provider": "security_guard",
                "model": "policy",
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "latency_ms": 0,
            },
        }

    async def expense_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_expense_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def budget_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_budget_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def savings_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_savings_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def investment_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_investment_agent(
            state=state, all_tools=all_tools, llm_provider=llm_provider
        )

    async def debt_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_debt_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def health_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_health_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def forecast_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_forecast_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def report_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_report_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def knowledge_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_knowledge_agent(
            state=state, all_tools=all_tools, llm_provider=llm_provider
        )

    async def document_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_document_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def advisor_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_financial_advisor_agent(
            state=state, all_tools=all_tools, llm_provider=llm_provider
        )

    async def simulation_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_scenario_simulation_agent(
            state=state, all_tools=all_tools, llm_provider=llm_provider
        )

    async def general_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return await run_general_agent(state=state, all_tools=all_tools, llm_provider=llm_provider)

    async def validate_response_node(state: FinPilotGraphState) -> FinPilotGraphState:
        clean_text = sanitize_llm_output(state.get("response", ""))
        return {"response": clean_text}

    async def persist_conversation_node(state: FinPilotGraphState) -> FinPilotGraphState:
        return {}

    graph = StateGraph(FinPilotGraphState)
    graph.add_node("load_conversation", load_conversation)
    graph.add_node("classify_intent", classify_intent_node)
    graph.add_node("blocked_response", blocked_response_node)
    graph.add_node("expense_agent", expense_node)
    graph.add_node("budget_agent", budget_node)
    graph.add_node("savings_agent", savings_node)
    graph.add_node("investment_agent", investment_node)
    graph.add_node("debt_agent", debt_node)
    graph.add_node("health_agent", health_node)
    graph.add_node("forecast_agent", forecast_node)
    graph.add_node("report_agent", report_node)
    graph.add_node("knowledge_agent", knowledge_node)
    graph.add_node("document_agent", document_node)
    graph.add_node("financial_advisor_agent", advisor_node)
    graph.add_node("scenario_simulation_agent", simulation_node)
    graph.add_node("general_response", general_node)
    graph.add_node("validate_response", validate_response_node)
    graph.add_node("persist_conversation", persist_conversation_node)

    graph.set_entry_point("load_conversation")
    graph.add_edge("load_conversation", "classify_intent")
    graph.add_conditional_edges(
        "classify_intent",
        route_agent,
        {
            "blocked_response": "blocked_response",
            "expense_agent": "expense_agent",
            "budget_agent": "budget_agent",
            "savings_agent": "savings_agent",
            "investment_agent": "investment_agent",
            "debt_agent": "debt_agent",
            "health_agent": "health_agent",
            "forecast_agent": "forecast_agent",
            "report_agent": "report_agent",
            "knowledge_agent": "knowledge_agent",
            "document_agent": "document_agent",
            "financial_advisor_agent": "financial_advisor_agent",
            "scenario_simulation_agent": "scenario_simulation_agent",
            "general_agent": "general_response",
        },
    )

    for target_node in (
        "blocked_response",
        "expense_agent",
        "budget_agent",
        "savings_agent",
        "investment_agent",
        "debt_agent",
        "health_agent",
        "forecast_agent",
        "report_agent",
        "knowledge_agent",
        "document_agent",
        "financial_advisor_agent",
        "scenario_simulation_agent",
        "general_response",
    ):
        graph.add_edge(target_node, "validate_response")

    graph.add_edge("validate_response", "persist_conversation")
    graph.add_edge("persist_conversation", END)

    return graph.compile(checkpointer=checkpointer)

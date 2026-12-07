"""Knowledge RAG Agent answering tax, regulatory, and personal-context finance questions."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    rag = results.get("search_shared_financial_knowledge", {})
    ov = results.get("get_financial_overview", {})
    passages = rag.get("passages", [])
    insufficient = bool(rag.get("insufficient_evidence", True)) or not passages

    if insufficient:
        msg = (
            "I could not find sufficient verified regulatory or tax documentation matching "
            "this question in the active knowledge base. Please verify official circulars or "
            "rephrase with the specific tax section or financial product."
        )
        return (
            msg,
            {"currency": currency, "insufficient_evidence": True, "citations": []},
            [],
        )

    snippets: list[str] = []
    citations_refs: list[str] = []
    for p in passages[:3]:
        snippets.append(
            f"{p.get('citation_id', '[?]')} {p.get('document_title')} "
            f"({p.get('source_authority')}): {p.get('excerpt', '')}"
        )
        citations_refs.append(f"rag:{p.get('document_title')}:{p.get('citation_id')}")

    summary = "Based on verified financial knowledge sources:\n\n" + "\n\n".join(snippets)
    if ov:
        summary += (
            f"\n\nYour current {currency} snapshot: Net Worth {ov.get('net_worth', '0.00')}, "
            f"Monthly Income {ov.get('total_income', '0.00')}."
        )

    return (
        summary,
        {
            "currency": currency,
            "trace_id": rag.get("trace_id"),
            "confidence": rag.get("confidence", 0.0),
            "insufficient_evidence": False,
            "citations": rag.get("citations", []),
            "overview": ov or None,
        },
        citations_refs,
    )


async def run_knowledge_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    msg_lower = state["user_message"].lower()
    calls: list[tuple[str, dict[str, Any]]] = [
        ("search_shared_financial_knowledge", {"query": state["user_message"], "top_k": 5})
    ]
    # Hybrid personal + knowledge grounding when query connects rules to user finances
    if any(
        tok in msg_lower for tok in ("my ", "i ", "me ", "am i", "portfolio", "savings", "budget")
    ):
        calls.append(("get_financial_overview", {"period": "monthly", "currency": currency}))
    if any(
        tok in msg_lower for tok in ("portfolio", "mutual fund", "stock", "equity", "ltcg", "stcg")
    ):
        calls.append(("get_investment_portfolio", {"currency": currency}))

    return await execute_agent_with_tools(
        state=state,
        agent_name="knowledge_agent",
        tool_calls=calls,
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Compare New vs Old tax regime deductions",
            "Analyse my spending",
            "Check my financial health",
        ],
    )

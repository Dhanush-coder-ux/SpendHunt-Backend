"""Document RAG Agent answering grounded questions from user-uploaded bills & statements."""

from typing import Any

from app.core.ai.base import LLMProvider
from app.modules.ai_agents.agents.base import execute_agent_with_tools
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool


def _fallback(results: dict[str, Any], currency: str) -> tuple[str, dict[str, Any], list[str]]:
    doc_rag = results.get("search_user_documents", {})
    cat_spend = results.get("get_spending_by_category", {})
    passages = doc_rag.get("passages", [])
    extractions = doc_rag.get("document_extractions", [])
    insufficient = (
        bool(doc_rag.get("insufficient_evidence", True)) and not passages and not extractions
    )

    if insufficient:
        msg = (
            "I could not find matching details in your uploaded documents. Upload or attach a "
            "receipt, bill, invoice, or statement and wait for indexing to complete."
        )
        return (
            msg,
            {"currency": currency, "insufficient_evidence": True, "citations": []},
            [],
        )

    sections: list[str] = []
    citations_refs: list[str] = []
    suggested_tx: dict[str, Any] | None = None

    if extractions:
        primary = extractions[0]
        ext_curr = primary.get("currency") or currency
        lines = [f"### {primary.get('file_name', 'Uploaded Document')}"]
        if primary.get("merchant_name"):
            lines.append(f"- **Merchant:** {primary['merchant_name']}")
        if primary.get("invoice_number") or primary.get("receipt_number"):
            ref_no = primary.get("invoice_number") or primary.get("receipt_number")
            lines.append(f"- **Invoice / Receipt No:** `{ref_no}`")
        if primary.get("transaction_date"):
            lines.append(f"- **Date:** {primary['transaction_date']}")
        if primary.get("subtotal_amount"):
            lines.append(f"- **Subtotal:** {ext_curr} {primary['subtotal_amount']}")
        if primary.get("cgst_amount"):
            lines.append(f"- **CGST:** {ext_curr} {primary['cgst_amount']}")
        if primary.get("sgst_amount"):
            lines.append(f"- **SGST:** {ext_curr} {primary['sgst_amount']}")
        if primary.get("igst_amount"):
            lines.append(f"- **IGST:** {ext_curr} {primary['igst_amount']}")
        if primary.get("total_tax_amount"):
            lines.append(f"- **Total Tax:** {ext_curr} {primary['total_tax_amount']}")
        if primary.get("total_amount"):
            lines.append(f"- **Grand Total:** **{ext_curr} {primary['total_amount']}**")
            suggested_tx = {
                "document_id": primary.get("document_id"),
                "file_name": primary.get("file_name"),
                "merchant_name": primary.get("merchant_name"),
                "transaction_date": primary.get("transaction_date"),
                "amount": primary.get("total_amount"),
                "currency": ext_curr,
                "invoice_number": primary.get("invoice_number") or primary.get("receipt_number"),
                "document_type": primary.get("document_type"),
                "total_tax_amount": primary.get("total_tax_amount"),
            }
        if primary.get("payment_method"):
            lines.append(f"- **Payment Method:** {primary['payment_method']}")
        sections.append("\n".join(lines))

    snippets: list[str] = []
    for p in passages[:3]:
        page_label = f" (Page {p.get('page_number')})" if p.get("page_number") else ""
        doc_t = p.get("document_title")
        cid = p.get("citation_id", "[?]")
        snippets.append(f"{cid} **{doc_t}{page_label}**: {p.get('excerpt', '')}")
        citations_refs.append(f"user_doc:{doc_t}:{cid}:p{p.get('page_number') or 1}")
    if snippets:
        sections.append("### Grounded Document Citations\n" + "\n\n".join(snippets))

    summary = "\n\n".join(sections)
    if cat_spend:
        summary += (
            f"\n\nTracked {currency} total expenses this period: "
            f"{cat_spend.get('total_expenses', '0.00')}."
        )

    return (
        summary,
        {
            "currency": currency,
            "trace_id": doc_rag.get("trace_id"),
            "confidence": doc_rag.get("confidence", 0.0),
            "insufficient_evidence": False,
            "citations": doc_rag.get("citations", []),
            "document_extractions": extractions,
            "suggested_transaction_draft": suggested_tx,
            "spending_by_category": cat_spend or None,
        },
        citations_refs,
    )


async def run_document_agent(
    *,
    state: FinPilotGraphState,
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
) -> FinPilotGraphState:
    currency = state.get("currency", "INR")
    msg_lower = state["user_message"].lower()
    attached_ids = list(state.get("attached_document_ids") or [])
    tool_args: dict[str, Any] = {"query": state["user_message"], "top_k": 5}
    if attached_ids:
        tool_args["document_ids"] = attached_ids

    calls: list[tuple[str, dict[str, Any]]] = [("search_user_documents", tool_args)]
    if any(tok in msg_lower for tok in ("budget", "compare", "spending", "expense", "category")):
        calls.append(("get_spending_by_category", {"period": "monthly", "currency": currency}))

    return await execute_agent_with_tools(
        state=state,
        agent_name="document_agent",
        tool_calls=calls,
        all_tools=all_tools,
        llm_provider=llm_provider,
        fallback_builder=_fallback,
        suggestions=[
            "Create transaction from this document",
            "Break down invoice taxes & line items",
            "Review extracted document amounts",
        ],
    )

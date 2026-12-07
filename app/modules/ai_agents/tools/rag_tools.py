"""Read-only, user-scoped LangChain StructuredTools for shared & private RAG retrieval."""

import asyncio
from datetime import date
from typing import Any
from uuid import UUID

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.core.ai.exceptions import AITimeoutError
from app.core.logging import get_logger
from app.modules.ai_agents.tools.financial_tools import FinancialToolContext
from app.modules.rag.schemas import CorpusScopeLiteral, RAGSearchRequest
from app.modules.rag.service import RAGService

logger = get_logger(__name__)


class _RAGQueryArgs(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=12)
    category: str | None = None
    jurisdiction: str | None = None
    as_of_date: date | None = None


class _UserDocQueryArgs(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=12)
    document_type: str | None = None
    document_ids: list[str] | None = None


async def _fetch_extractions_for_docs(
    *,
    ctx: FinancialToolContext,
    doc_ids: list[UUID],
) -> list[dict[str, Any]]:
    from app.modules.rag.repository import RAGRepository
    from app.modules.rag.schemas import DocumentExtractionResponse

    if not doc_ids:
        return []
    repo = RAGRepository(ctx.session)
    summaries: list[dict[str, Any]] = []
    for did in doc_ids[:5]:
        doc = await repo.get_user_document(document_id=did, user_id=ctx.user_id)
        if doc is None:
            continue
        ext = await repo.get_latest_extraction(user_id=ctx.user_id, document_id=did)
        if ext is None:
            summaries.append(
                {
                    "document_id": str(doc.id),
                    "file_name": doc.original_file_name,
                    "document_type": doc.document_type,
                    "ocr_status": doc.ocr_status,
                    "indexing_status": doc.indexing_status,
                    "page_count": doc.page_count,
                }
            )
            continue
        dto = DocumentExtractionResponse.model_validate(ext)
        summaries.append(
            {
                "document_id": str(doc.id),
                "extraction_id": str(dto.id),
                "file_name": doc.original_file_name,
                "document_type": dto.document_type,
                "merchant_name": dto.merchant_name,
                "merchant_address": dto.merchant_address,
                "invoice_number": dto.invoice_number,
                "receipt_number": dto.receipt_number,
                "transaction_date": dto.transaction_date.isoformat()
                if dto.transaction_date
                else None,
                "due_date": dto.due_date.isoformat() if dto.due_date else None,
                "currency": dto.currency,
                "subtotal_amount": str(dto.subtotal_amount)
                if dto.subtotal_amount is not None
                else None,
                "cgst_amount": str(dto.cgst_amount) if dto.cgst_amount is not None else None,
                "sgst_amount": str(dto.sgst_amount) if dto.sgst_amount is not None else None,
                "igst_amount": str(dto.igst_amount) if dto.igst_amount is not None else None,
                "total_tax_amount": str(dto.total_tax_amount)
                if dto.total_tax_amount is not None
                else None,
                "discount_amount": str(dto.discount_amount)
                if dto.discount_amount is not None
                else None,
                "total_amount": str(dto.total_amount) if dto.total_amount is not None else None,
                "payment_method": dto.payment_method,
                "line_items": dto.line_items_json[:12],
                "reconciliation_warnings": dto.reconciliation_warnings_json,
                "review_status": dto.review_status,
                "overall_confidence": str(dto.overall_confidence),
            }
        )
    return summaries


async def _run_rag_tool(
    ctx: FinancialToolContext,
    *,
    query: str,
    scope: CorpusScopeLiteral,
    top_k: int = 5,
    category: str | None = None,
    jurisdiction: str | None = None,
    document_type: str | None = None,
    document_ids: list[str] | None = None,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    svc = RAGService(session=ctx.session)
    if scope in ("shared_knowledge", "combined"):
        from app.modules.rag.ingestion_service import DocumentIngestionService

        await DocumentIngestionService(session=ctx.session).ensure_seed_knowledge_loaded()
    uid: UUID | None = None if scope == "shared_knowledge" else ctx.user_id

    parsed_doc_ids: list[UUID] | None = None
    if document_ids:
        temp_ids: list[UUID] = []
        for raw_id in document_ids:
            try:
                temp_ids.append(UUID(str(raw_id)))
            except ValueError:
                continue
        parsed_doc_ids = temp_ids or None

    req = RAGSearchRequest(
        query=query,
        scope=scope,
        top_k=top_k,
        category=category,
        jurisdiction=jurisdiction,
        document_type=document_type,
        document_ids=parsed_doc_ids,
        as_of_date=as_of_date,
    )
    try:
        res = await asyncio.wait_for(
            svc.search(user_id=uid, request=req, auto_commit=False),
            timeout=ctx.timeout_seconds,
        )
    except TimeoutError as exc:
        logger.warning("ai_rag_tool_timeout", extra={"scope": scope})
        raise AITimeoutError(f"RAG tool '{scope}' timed out.") from exc

    doc_extractions: list[dict[str, Any]] = []
    if scope == "private_documents":
        target_ids = list(parsed_doc_ids or [])
        for r in res.results:
            if r.document_id not in target_ids:
                target_ids.append(r.document_id)
        doc_extractions = await _fetch_extractions_for_docs(ctx=ctx, doc_ids=target_ids)

    return {
        "trace_id": str(res.trace_id),
        "scope": res.scope,
        "confidence": res.confidence,
        "insufficient_evidence": res.insufficient_evidence and not doc_extractions,
        "rewritten_queries": res.rewritten_queries,
        "document_extractions": doc_extractions,
        "passages": [
            {
                "citation_id": r.citation.citation_id,
                "document_id": str(r.document_id),
                "document_title": r.document_title,
                "source_authority": r.source_authority,
                "section_title": r.section_title,
                "page_number": r.page_number,
                "excerpt": r.parent_context,
                "score": r.rerank_score,
                "corpus": r.corpus,
            }
            for r in res.results
        ],
        "citations": [c.model_dump(mode="json") for c in res.citations],
    }


def build_rag_tools(ctx: FinancialToolContext) -> list[StructuredTool]:
    """Build read-only LangChain RAG tools bound strictly to `ctx.user_id`."""

    async def _search_shared_knowledge(
        query: str,
        top_k: int = 5,
        category: str | None = None,
        jurisdiction: str | None = None,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        return await _run_rag_tool(
            ctx,
            query=query,
            scope="shared_knowledge",
            top_k=top_k,
            category=category,
            jurisdiction=jurisdiction,
            as_of_date=as_of_date,
        )

    async def _search_user_documents(
        query: str,
        top_k: int = 5,
        document_type: str | None = None,
        document_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        return await _run_rag_tool(
            ctx,
            query=query,
            scope="private_documents",
            top_k=top_k,
            document_type=document_type,
            document_ids=document_ids,
        )

    return [
        StructuredTool.from_function(
            coroutine=_search_shared_knowledge,
            name="search_shared_financial_knowledge",
            description=(
                "Retrieve verified regulatory, tax (80C/80D/LTCG/STCG), RBI, SEBI, NPS, "
                "and financial guide passages with source citations."
            ),
            args_schema=_RAGQueryArgs,
        ),
        StructuredTool.from_function(
            coroutine=_search_user_documents,
            name="search_user_documents",
            description=(
                "Retrieve passages and extracted evidence strictly from the authenticated "
                "user's own uploaded receipts, bills, invoices, and statements."
            ),
            args_schema=_UserDocQueryArgs,
        ),
    ]

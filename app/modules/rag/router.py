"""FastAPI routers for private Document Upload/OCR/Review and Hybrid RAG endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.ai import LLMProvider, get_llm_provider
from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.exceptions import AuthorizationError
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import (
    AuthContext,
    get_app_settings,
    get_current_auth_context,
    get_db,
    get_redis,
    rate_limit,
)
from app.modules.authentication.schemas import MessageResponse
from app.modules.rag.exceptions import (
    DocumentNotFoundError,
    ExtractionNotFoundError,
    IngestionJobNotFoundError,
    RetrievalTraceNotFoundError,
)
from app.modules.rag.ingestion_service import DocumentIngestionService
from app.modules.rag.repository import RAGRepository
from app.modules.rag.schemas import (
    DocumentDetailResponse,
    DocumentExtractionResponse,
    DocumentStatusResponse,
    DocumentTransactionProposalResponse,
    DocumentTypeLiteral,
    DocumentUploadResponse,
    ExtractionReviewRequest,
    IndexingStatusLiteral,
    IngestionJobResponse,
    KnowledgeDocumentResponse,
    KnowledgeSourceCreateRequest,
    KnowledgeSourceSummaryResponse,
    OCRStatusLiteral,
    ProposeTransactionFromDocumentRequest,
    RAGAskRequest,
    RAGAskResponse,
    RAGSearchRequest,
    RAGSearchResponse,
    RetrievalAuditResponse,
    UserDocumentResponse,
)
from app.modules.rag.service import RAGService

documents_router = APIRouter(prefix="/documents", tags=["Documents & OCR"])
rag_router = APIRouter(prefix="/rag", tags=["RAG Knowledge & Search"])


def _get_ingestion_service(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    redis_client: Redis = Depends(get_redis),
) -> DocumentIngestionService:
    return DocumentIngestionService(session=db, settings=settings, redis_client=redis_client)


def get_rag_llm_provider(settings: Settings = Depends(get_app_settings)) -> LLMProvider:
    """Resolve active LLMProvider cleanly from FastAPI settings dependency."""
    return get_llm_provider(settings)


def _get_rag_service(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    redis_client: Redis = Depends(get_redis),
    llm: LLMProvider = Depends(get_rag_llm_provider),
) -> RAGService:
    return RAGService(session=db, settings=settings, redis_client=redis_client, llm_provider=llm)


def _require_admin(auth: AuthContext) -> None:
    if auth.user.role != "admin":
        raise AuthorizationError("Administrator privileges required for knowledge base management.")


# ------------------------------------------------------------------
# Private User Document & OCR Lifecycle (/api/v1/documents)
# ------------------------------------------------------------------


@documents_router.post(
    "/upload",
    response_model=APIResponse[DocumentUploadResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(scope="doc_upload", limit=20, window_seconds=60))],
    summary="Upload receipt, bill, invoice, or statement for OCR & vector indexing",
)
async def upload_document(
    file: UploadFile = File(...),
    document_type: DocumentTypeLiteral | None = Form(default=None),
    process_sync: bool = Query(default=False),
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[DocumentUploadResponse]:
    content = await file.read()
    res = await service.upload_document(
        user_id=auth.user.id,
        filename=file.filename or "document",
        content_type=file.content_type,
        content=content,
        document_type_hint=document_type,
        process_sync=process_sync,
    )
    return APIResponse(data=res)


@documents_router.get(
    "",
    response_model=PaginatedResponse[UserDocumentResponse],
    summary="List authenticated user's uploaded financial documents",
)
async def list_documents(
    document_type: DocumentTypeLiteral | None = Query(default=None),
    ocr_status: OCRStatusLiteral | None = Query(default=None),
    indexing_status: IndexingStatusLiteral | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[UserDocumentResponse]:
    repo = RAGRepository(db)
    items, total = await repo.list_user_documents(
        user_id=auth.user.id,
        document_type=document_type,
        ocr_status=ocr_status,
        indexing_status=indexing_status,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=[UserDocumentResponse.model_validate(item) for item in items],
        meta=PaginationMeta(
            page=page, page_size=page_size, total_items=total, total_pages=total_pages
        ),
    )


@documents_router.get(
    "/{document_id}",
    response_model=APIResponse[DocumentDetailResponse],
    summary="Get document detail, chunk count, latest extraction, and job status",
)
async def get_document_detail(
    document_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[DocumentDetailResponse]:
    repo = RAGRepository(db)
    doc = await repo.get_user_document(document_id=document_id, user_id=auth.user.id)
    if doc is None:
        raise DocumentNotFoundError()
    chunks = await repo.count_user_chunks(user_id=auth.user.id, document_id=doc.id)
    ext = await repo.get_latest_extraction(user_id=auth.user.id, document_id=doc.id)
    job = await repo.get_latest_job_for_document(user_id=auth.user.id, document_id=doc.id)
    return APIResponse(
        data=DocumentDetailResponse(
            document=UserDocumentResponse.model_validate(doc),
            chunk_count=chunks,
            latest_extraction=DocumentExtractionResponse.model_validate(ext) if ext else None,
            latest_job=IngestionJobResponse.model_validate(job) if job else None,
        )
    )


@documents_router.delete(
    "/{document_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete user document binary, vector chunks, and extracted records",
)
async def delete_document(
    document_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[MessageResponse]:
    await service.delete_user_document(user_id=auth.user.id, document_id=document_id)
    return APIResponse(data=MessageResponse(message="Document and vector chunks deleted."))


@documents_router.get(
    "/{document_id}/status",
    response_model=APIResponse[DocumentStatusResponse],
    summary="Check OCR & indexing job progress for a user document",
)
async def get_document_status(
    document_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[DocumentStatusResponse]:
    repo = RAGRepository(db)
    doc = await repo.get_user_document(document_id=document_id, user_id=auth.user.id)
    if doc is None:
        raise DocumentNotFoundError()
    chunks = await repo.count_user_chunks(user_id=auth.user.id, document_id=doc.id)
    ext = await repo.get_latest_extraction(user_id=auth.user.id, document_id=doc.id)
    job = await repo.get_latest_job_for_document(user_id=auth.user.id, document_id=doc.id)
    return APIResponse(
        data=DocumentStatusResponse(
            document_id=doc.id,
            ocr_status=doc.ocr_status,
            indexing_status=doc.indexing_status,
            chunk_count=chunks,
            has_extraction=ext is not None,
            latest_job=IngestionJobResponse.model_validate(job) if job else None,
        )
    )


@documents_router.get(
    "/{document_id}/extraction",
    response_model=APIResponse[DocumentExtractionResponse],
    summary="Get structured OCR & financial extraction for a user document",
)
async def get_document_extraction(
    document_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[DocumentExtractionResponse]:
    repo = RAGRepository(db)
    doc = await repo.get_user_document(document_id=document_id, user_id=auth.user.id)
    if doc is None:
        raise DocumentNotFoundError()
    ext = await repo.get_latest_extraction(user_id=auth.user.id, document_id=doc.id)
    if ext is None:
        raise ExtractionNotFoundError()
    return APIResponse(data=DocumentExtractionResponse.model_validate(ext))


@documents_router.get(
    "/{document_id}/extracted-data",
    response_model=APIResponse[DocumentExtractionResponse],
    summary="Alias endpoint returning structured extracted financial data",
)
async def get_document_extracted_data(
    document_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[DocumentExtractionResponse]:
    return await get_document_extraction(document_id=document_id, auth=auth, db=db)


@documents_router.post(
    "/{document_id}/ocr",
    response_model=APIResponse[DocumentExtractionResponse],
    summary="Execute or refresh OCR and structured financial field extraction",
)
async def run_document_ocr(
    document_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[DocumentExtractionResponse]:
    await service.trigger_reprocess(
        user_id=auth.user.id, document_id=document_id, process_sync=True
    )
    repo = RAGRepository(db)
    ext = await repo.get_latest_extraction(user_id=auth.user.id, document_id=document_id)
    if ext is None:
        raise ExtractionNotFoundError()
    return APIResponse(data=DocumentExtractionResponse.model_validate(ext))


@documents_router.post(
    "/{document_id}/extract",
    response_model=APIResponse[DocumentExtractionResponse],
    summary="Trigger structured financial data extraction on uploaded document",
)
async def run_document_extract(
    document_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[DocumentExtractionResponse]:
    return await run_document_ocr(document_id=document_id, auth=auth, service=service, db=db)


@documents_router.post(
    "/{document_id}/reprocess",
    response_model=APIResponse[IngestionJobResponse],
    summary="Reprocess document OCR, chunking, and vector indexing",
)
async def reprocess_document(
    document_id: UUID,
    process_sync: bool = Query(default=False),
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[IngestionJobResponse]:
    job = await service.trigger_reprocess(
        user_id=auth.user.id, document_id=document_id, process_sync=process_sync
    )
    return APIResponse(data=IngestionJobResponse.model_validate(job))


@documents_router.post(
    "/{document_id}/review",
    response_model=APIResponse[DocumentExtractionResponse],
    summary="Submit human corrections & confirmation for OCR extracted values",
)
async def review_document_extraction(
    document_id: UUID,
    payload: ExtractionReviewRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[DocumentExtractionResponse]:
    ext = await service.review_extraction(
        user_id=auth.user.id, document_id=document_id, payload=payload
    )
    return APIResponse(data=DocumentExtractionResponse.model_validate(ext))


@documents_router.post(
    "/{document_id}/propose-transaction",
    response_model=APIResponse[DocumentTransactionProposalResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create HITL AIProposedAction from extracted document fields (never auto-posts)",
)
async def propose_transaction_from_document(
    document_id: UUID,
    payload: ProposeTransactionFromDocumentRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[DocumentTransactionProposalResponse]:
    res = await service.propose_transaction_from_extraction(
        user_id=auth.user.id, document_id=document_id, payload=payload
    )
    return APIResponse(data=res)


# ------------------------------------------------------------------
# Hybrid RAG Search, Q&A, Sources & Traces (/api/v1/rag)
# ------------------------------------------------------------------


@rag_router.post(
    "/search",
    response_model=APIResponse[RAGSearchResponse],
    dependencies=[Depends(rate_limit(scope="rag_search", limit=40, window_seconds=60))],
    summary="Run hybrid dense+FTS RAG search across shared knowledge and/or private docs",
)
async def rag_search(
    payload: RAGSearchRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RAGService = Depends(_get_rag_service),
    ingestion_service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[RAGSearchResponse]:
    if payload.scope in ("shared_knowledge", "combined"):
        await ingestion_service.ensure_seed_knowledge_loaded()
    res = await service.search(user_id=auth.user.id, request=payload)
    return APIResponse(data=res)


@rag_router.post(
    "/ask",
    response_model=APIResponse[RAGAskResponse],
    dependencies=[Depends(rate_limit(scope="rag_ask", limit=30, window_seconds=60))],
    summary="Ask a source-grounded financial or document question with verified citations",
)
async def rag_ask(
    payload: RAGAskRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RAGService = Depends(_get_rag_service),
    ingestion_service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[RAGAskResponse]:
    if payload.scope in ("shared_knowledge", "combined"):
        await ingestion_service.ensure_seed_knowledge_loaded()
    res = await service.ask(user_id=auth.user.id, request=payload)
    return APIResponse(data=res)


@rag_router.get(
    "/sources",
    response_model=APIResponse[list[KnowledgeSourceSummaryResponse]],
    summary="List active shared financial knowledge sources & current versions",
)
async def list_knowledge_sources(
    jurisdiction: str | None = Query(default=None),
    category: str | None = Query(default=None),
    only_current: bool = Query(default=True),
    auth: AuthContext = Depends(get_current_auth_context),
    ingestion_service: DocumentIngestionService = Depends(_get_ingestion_service),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[list[KnowledgeSourceSummaryResponse]]:
    _ = auth
    await ingestion_service.ensure_seed_knowledge_loaded()
    repo = RAGRepository(db)
    sources = await repo.list_sources_with_documents(
        jurisdiction=jurisdiction, category=category, only_current=only_current
    )
    out = [
        KnowledgeSourceSummaryResponse(
            id=s.id,
            name=s.name,
            source_type=s.source_type,
            authority=s.authority,
            jurisdiction=s.jurisdiction,
            trust_tier=s.trust_tier,
            is_active=s.is_active,
            documents=[KnowledgeDocumentResponse.model_validate(d) for d in s.documents],
        )
        for s in sources
    ]
    return APIResponse(data=out)


@rag_router.post(
    "/sources",
    response_model=APIResponse[KnowledgeDocumentResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Admin-only: publish & index a versioned shared financial knowledge document",
)
async def create_knowledge_source_document(
    payload: KnowledgeSourceCreateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[KnowledgeDocumentResponse]:
    _require_admin(auth)
    doc, _chunks = await service.upsert_and_index_knowledge_document(
        payload=payload, admin_user_id=auth.user.id
    )
    return APIResponse(data=KnowledgeDocumentResponse.model_validate(doc))


@rag_router.delete(
    "/sources/{document_id}",
    response_model=APIResponse[MessageResponse],
    summary="Admin-only: archive/deprecate a shared knowledge document version",
)
async def archive_knowledge_document(
    document_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: DocumentIngestionService = Depends(_get_ingestion_service),
) -> APIResponse[MessageResponse]:
    _require_admin(auth)
    await service.archive_knowledge_document(document_id=document_id, admin_user_id=auth.user.id)
    return APIResponse(data=MessageResponse(message="Knowledge document archived."))


@rag_router.get(
    "/citations/{trace_id}",
    response_model=APIResponse[RetrievalAuditResponse],
    summary="Inspect retrieval audit trace & verified citations for a RAG query",
)
async def get_retrieval_citations(
    trace_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[RetrievalAuditResponse]:
    repo = RAGRepository(db)
    audit = await repo.get_retrieval_audit(trace_id=trace_id, user_id=auth.user.id)
    if audit is None:
        raise RetrievalTraceNotFoundError()
    return APIResponse(data=RetrievalAuditResponse.model_validate(audit))


@rag_router.get(
    "/jobs/{job_id}",
    response_model=APIResponse[IngestionJobResponse],
    summary="Check background ingestion job status (strictly owner-scoped)",
)
async def get_ingestion_job_status(
    job_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[IngestionJobResponse]:
    repo = RAGRepository(db)
    job = await repo.get_ingestion_job(job_id=job_id, user_id=auth.user.id)
    if job is None:
        raise IngestionJobNotFoundError()
    return APIResponse(data=IngestionJobResponse.model_validate(job))

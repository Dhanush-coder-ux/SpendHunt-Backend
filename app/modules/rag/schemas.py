"""Pydantic v2 schemas for document lifecycle, OCR extraction, RAG search/ask, and jobs."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.constants import MONEY_QUANTIZE, SUPPORTED_CURRENCIES

DocumentTypeLiteral = Literal[
    "receipt",
    "bill",
    "invoice",
    "bank_statement",
    "credit_card_statement",
    "loan_statement",
    "investment_statement",
    "tax_document",
    "other",
]
OCRStatusLiteral = Literal["pending", "processing", "completed", "failed"]
IndexingStatusLiteral = Literal["pending", "processing", "completed", "failed", "retrying"]
ReviewStatusLiteral = Literal["pending_review", "reviewed", "approved", "rejected"]
CorpusScopeLiteral = Literal["shared_knowledge", "private_documents", "combined"]
KnowledgeSourceTypeLiteral = Literal[
    "rbi", "sebi", "income_tax", "nps", "pf_ppf", "curated_guide", "policy", "glossary"
]


def _quantize_opt_money(val: Decimal | None) -> Decimal | None:
    if val is None:
        return None
    return val.quantize(MONEY_QUANTIZE)


class ExtractedLineItem(BaseModel):
    """Individual structured line item parsed from a receipt, bill, or statement."""

    description: str = Field(..., min_length=1, max_length=255)
    quantity: Decimal = Field(default=Decimal("1.00"))
    unit: str | None = Field(default=None, max_length=32)
    unit_price: Decimal | None = None
    tax_rate: Decimal | None = None
    tax_amount: Decimal | None = None
    line_total: Decimal | None = None
    transaction_date: date | None = None
    entry_type: Literal["debit", "credit", "item"] = "item"


class StructuredDocumentExtractionPayload(BaseModel):
    """Canonical structured extraction payload produced by OCR + parsing/Gemini Vision."""

    document_type: DocumentTypeLiteral = "other"
    merchant_name: str | None = None
    merchant_address: str | None = None
    transaction_date: date | None = None
    due_date: date | None = None
    subtotal_amount: Decimal | None = None
    cgst_amount: Decimal | None = None
    sgst_amount: Decimal | None = None
    igst_amount: Decimal | None = None
    other_tax_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    total_tax_amount: Decimal | None = None
    discount_amount: Decimal | None = None
    shipping_amount: Decimal | None = None
    round_off_amount: Decimal | None = None
    total_amount: Decimal | None = None
    amount_paid: Decimal | None = None
    outstanding_amount: Decimal | None = None
    currency: str = Field(default="INR", min_length=3, max_length=3)
    payment_method: str | None = None
    account_hint: str | None = None
    invoice_number: str | None = None
    receipt_number: str | None = None
    line_items: list[ExtractedLineItem] = Field(default_factory=list)
    field_confidences: dict[str, float] = Field(default_factory=dict)
    ambiguous_fields: list[dict[str, Any]] = Field(default_factory=list)
    source_references: dict[str, dict[str, Any]] = Field(default_factory=dict)
    reconciliation_warnings: list[str] = Field(default_factory=list)
    overall_confidence: Decimal = Field(default=Decimal("0.0000"))
    raw_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "subtotal_amount",
        "cgst_amount",
        "sgst_amount",
        "igst_amount",
        "other_tax_amount",
        "tax_amount",
        "total_tax_amount",
        "discount_amount",
        "shipping_amount",
        "round_off_amount",
        "total_amount",
        "amount_paid",
        "outstanding_amount",
    )
    @classmethod
    def quantize_amounts(cls, v: Decimal | None) -> Decimal | None:
        """Normalize monetary fields to 2 decimal places."""
        return _quantize_opt_money(v)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, v: str) -> str:
        """Normalize ISO 4217 currency code."""
        code = v.strip().upper()
        return code if code in SUPPORTED_CURRENCIES else "INR"


class DocumentUploadResponse(BaseModel):
    """Response returned immediately upon validated document upload & job dispatch."""

    document_id: UUID
    job_id: UUID
    file_name: str
    mime_type: str
    document_type: DocumentTypeLiteral
    file_size_bytes: int
    sha256_hash: str
    ocr_status: OCRStatusLiteral
    indexing_status: IndexingStatusLiteral
    deduplicated: bool = False
    created_at: datetime


class UserDocumentResponse(BaseModel):
    """Private user document metadata view."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    file_name: str
    original_file_name: str
    mime_type: str
    file_extension: str
    document_type: DocumentTypeLiteral
    file_size_bytes: int
    sha256_hash: str
    ocr_status: OCRStatusLiteral
    indexing_status: IndexingStatusLiteral
    page_count: int
    language: str
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class DocumentExtractionResponse(BaseModel):
    """Structured financial extraction response with Decimal totals & warnings."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_document_id: UUID
    user_id: UUID
    extraction_version: int
    provider_name: str
    model_name: str
    document_type: DocumentTypeLiteral
    merchant_name: str | None = None
    merchant_address: str | None = None
    transaction_date: date | None = None
    due_date: date | None = None
    subtotal_amount: Decimal | None = None
    cgst_amount: Decimal | None = None
    sgst_amount: Decimal | None = None
    igst_amount: Decimal | None = None
    other_tax_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    total_tax_amount: Decimal | None = None
    discount_amount: Decimal | None = None
    shipping_amount: Decimal | None = None
    round_off_amount: Decimal | None = None
    total_amount: Decimal | None = None
    amount_paid: Decimal | None = None
    outstanding_amount: Decimal | None = None
    currency: str
    payment_method: str | None = None
    account_hint: str | None = None
    invoice_number: str | None = None
    receipt_number: str | None = None
    line_items_json: list[dict[str, Any]] = Field(default_factory=list)
    structured_payload_json: dict[str, Any] = Field(default_factory=dict)
    field_confidences_json: dict[str, float] = Field(default_factory=dict)
    ambiguous_fields: list[dict[str, Any]] = Field(default_factory=list)
    source_references: dict[str, dict[str, Any]] = Field(default_factory=dict)
    reconciliation_warnings_json: list[str] = Field(default_factory=list)
    overall_confidence: Decimal
    review_status: ReviewStatusLiteral
    reviewed_by_user_at: datetime | None = None
    user_corrected_json: dict[str, Any] | None = None
    proposed_action_id: UUID | None = None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def populate_rich_fields_from_payload(self) -> "DocumentExtractionResponse":
        """Hydrate extended tax/payment/reference fields cleanly from structured_payload_json."""
        sp = self.structured_payload_json or {}
        if self.merchant_address is None:
            self.merchant_address = sp.get("merchant_address")
        if self.receipt_number is None:
            self.receipt_number = sp.get("receipt_number")
        for attr in (
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
            "other_tax_amount",
            "total_tax_amount",
            "shipping_amount",
            "round_off_amount",
            "amount_paid",
            "outstanding_amount",
        ):
            if getattr(self, attr) is None and sp.get(attr) is not None:
                setattr(self, attr, Decimal(str(sp[attr])).quantize(MONEY_QUANTIZE))
        if self.total_tax_amount is None and self.tax_amount is not None:
            self.total_tax_amount = self.tax_amount
        if not self.ambiguous_fields and isinstance(sp.get("ambiguous_fields"), list):
            self.ambiguous_fields = list(sp["ambiguous_fields"])
        if not self.source_references and isinstance(sp.get("source_references"), dict):
            self.source_references = dict(sp["source_references"])
        return self


class DocumentDetailResponse(BaseModel):
    """Combined user document detail, chunk stats, and latest extraction."""

    document: UserDocumentResponse
    chunk_count: int
    latest_extraction: DocumentExtractionResponse | None = None
    latest_job: "IngestionJobResponse | None" = None


class IngestionJobResponse(BaseModel):
    """Async document ingestion / OCR / indexing job status."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None = None
    user_document_id: UUID | None = None
    knowledge_document_id: UUID | None = None
    job_type: str
    queue_name: str
    celery_task_id: str | None = None
    status: str
    attempt_count: int
    max_attempts: int
    stage: str
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    metrics_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class DocumentStatusResponse(BaseModel):
    """Current processing status for a user document."""

    document_id: UUID
    ocr_status: OCRStatusLiteral
    indexing_status: IndexingStatusLiteral
    chunk_count: int
    has_extraction: bool
    latest_job: IngestionJobResponse | None = None


class ExtractionReviewRequest(BaseModel):
    """User corrections and review confirmation for OCR extracted values."""

    review_status: Literal["reviewed", "approved", "rejected"] = "reviewed"
    merchant_name: str | None = Field(default=None, max_length=200)
    transaction_date: date | None = None
    total_amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    tax_amount: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    invoice_number: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)


class ProposeTransactionFromDocumentRequest(BaseModel):
    """Request to turn verified/extracted document fields into a HITL Transaction proposal."""

    account_id: UUID
    category_id: UUID | None = None
    transaction_type: Literal["expense", "income"] = "expense"
    conversation_id: UUID | None = None
    description_override: str | None = Field(default=None, max_length=255)
    merchant_override: str | None = Field(default=None, max_length=150)
    amount_override: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    currency_override: str | None = Field(default=None, min_length=3, max_length=3)
    transaction_date_override: date | None = None
    reference_number_override: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class DocumentTransactionProposalResponse(BaseModel):
    """Returned HITL transaction proposal linked to a DocumentExtraction."""

    proposed_action_id: UUID
    conversation_id: UUID
    document_id: UUID
    extraction_id: UUID
    action_type: Literal["create_transaction"] = "create_transaction"
    status: str
    title: str
    description: str
    payload_json: dict[str, Any]


class KnowledgeSourceCreateRequest(BaseModel):
    """Admin request to register/update a shared knowledge source & document version."""

    source_name: str = Field(..., min_length=2, max_length=160)
    source_type: KnowledgeSourceTypeLiteral
    authority: str = Field(..., min_length=2, max_length=160)
    jurisdiction: str = Field(default="IN", min_length=2, max_length=32)
    base_url: str | None = Field(default=None, max_length=1024)
    title: str = Field(..., min_length=2, max_length=240)
    category: str = Field(..., min_length=2, max_length=64)
    version: str = Field(default="1.0", min_length=1, max_length=48)
    effective_from: date | None = None
    effective_until: date | None = None
    source_uri: str | None = Field(default=None, max_length=1024)
    raw_text: str = Field(..., min_length=20, max_length=500000)
    language: str = Field(default="en", min_length=2, max_length=16)
    supersede_previous: bool = True
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class KnowledgeDocumentResponse(BaseModel):
    """Public metadata view for an indexed shared financial knowledge document."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    title: str
    category: str
    jurisdiction: str
    version: str
    is_current: bool
    effective_from: date | None = None
    effective_until: date | None = None
    source_uri: str | None = None
    language: str
    status: str
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class KnowledgeSourceSummaryResponse(BaseModel):
    """Shared financial knowledge source alongside its indexed document count."""

    id: UUID
    name: str
    source_type: KnowledgeSourceTypeLiteral
    authority: str
    jurisdiction: str
    trust_tier: str
    is_active: bool
    documents: list[KnowledgeDocumentResponse] = Field(default_factory=list)


class RAGCitation(BaseModel):
    """Verified source citation bound strictly to a retrieved DB chunk & document."""

    citation_id: str
    chunk_id: UUID
    parent_chunk_id: UUID | None = None
    corpus: Literal["shared_knowledge", "private_documents"]
    document_id: UUID
    document_title: str
    source_authority: str
    section_title: str | None = None
    page_number: int | None = None
    version: str | None = None
    effective_from: date | None = None
    score: float
    excerpt: str


class RAGSearchRequest(BaseModel):
    """Request for advanced hybrid search (pgvector + FTS + RRF + Reranking)."""

    query: str = Field(..., min_length=2, max_length=2000)
    scope: CorpusScopeLiteral = "combined"
    top_k: int = Field(default=6, ge=1, le=20)
    category: str | None = Field(default=None, max_length=64)
    jurisdiction: str | None = Field(default=None, max_length=32)
    document_type: DocumentTypeLiteral | None = None
    document_ids: list[UUID] | None = None
    as_of_date: date | None = None
    only_current: bool = True
    enable_hyde: bool = False
    conversation_history: list[dict[str, str]] = Field(default_factory=list)


class RAGRetrievedChunkView(BaseModel):
    """Serialized retrieved & compressed chunk returned by RAG search."""

    chunk_id: UUID
    parent_chunk_id: UUID | None = None
    corpus: Literal["shared_knowledge", "private_documents"]
    document_id: UUID
    document_title: str
    source_authority: str
    section_title: str | None = None
    page_number: int | None = None
    content: str
    parent_context: str
    rrf_score: float
    rerank_score: float
    citation: RAGCitation


class RAGSearchResponse(BaseModel):
    """Response from hybrid RAG search including trace ID & citations."""

    trace_id: UUID
    original_query: str
    rewritten_queries: list[str]
    scope: CorpusScopeLiteral
    results: list[RAGRetrievedChunkView]
    citations: list[RAGCitation]
    confidence: float
    insufficient_evidence: bool
    self_rag_attempts: int
    cache_hit: bool
    latency_ms: int


class RAGAskRequest(RAGSearchRequest):
    """Request to ask a grounded financial knowledge or document question."""

    conversation_id: UUID | None = None


class RAGAskResponse(BaseModel):
    """Source-grounded answer produced with validated citations and safety checks."""

    trace_id: UUID
    answer: str
    scope: CorpusScopeLiteral
    confidence: float
    insufficient_evidence: bool
    citations: list[RAGCitation]
    rewritten_queries: list[str]
    self_rag_attempts: int
    cache_hit: bool
    latency_ms: int


class RetrievalAuditResponse(BaseModel):
    """Full audit record for a historical RAG trace & its validated citations."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None = None
    conversation_id: UUID | None = None
    query_text: str
    rewritten_queries_json: list[str]
    corpus_scope: CorpusScopeLiteral
    filters_json: dict[str, Any]
    dense_hits_count: int
    sparse_hits_count: int
    reranked_count: int
    selected_chunk_ids_json: list[str]
    citations_json: list[dict[str, Any]]
    confidence_score: Decimal
    self_rag_attempts: int
    cache_hit: bool
    latency_ms: int
    status: str
    created_at: datetime

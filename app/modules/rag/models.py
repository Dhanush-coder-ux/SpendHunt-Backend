"""SQLAlchemy 2.x ORM models for Shared Knowledge RAG, Private Documents, OCR, and Audits."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator, TypeEngine

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin

DEFAULT_VECTOR_DIM = 768


class EmbeddingVector(TypeDecorator[list[float]]):
    """Cross-dialect embedding vector: native pgvector on PostgreSQL, JSON list on SQLite."""

    impl = JSON
    cache_ok = True

    def __init__(self, dim: int = DEFAULT_VECTOR_DIM) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        """Select native Vector(dim) for PostgreSQL and JSON elsewhere."""
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: list[float] | None, dialect: Dialect) -> list[float] | None:
        """Convert vector payload cleanly for bind parameter."""
        if value is None:
            return None
        return [float(x) for x in value]

    def process_result_value(self, value: Any, dialect: Dialect) -> list[float] | None:
        """Convert DB result back into Python float list."""
        if value is None:
            return None
        return [float(x) for x in value]


class KnowledgeSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Shared verified financial knowledge provider registry (RBI, SEBI, ITax, Guides)."""

    __tablename__ = "knowledge_sources"
    __table_args__ = (
        UniqueConstraint("name", "jurisdiction", name="uq_knowledge_sources_name_jur"),
        Index("ix_knowledge_sources_type_active", "source_type", "is_active"),
        CheckConstraint(
            "source_type IN ("
            "'rbi', 'sebi', 'income_tax', 'nps', 'pf_ppf', 'curated_guide', 'policy', 'glossary'"
            ")",
            name="knowledge_source_type_valid",
        ),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_type: Mapped[str] = mapped_column(String(48), nullable=False)
    authority: Mapped[str] = mapped_column(String(160), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    jurisdiction: Mapped[str] = mapped_column(
        String(32), default="IN", server_default="IN", nullable=False
    )
    trust_tier: Mapped[str] = mapped_column(
        String(32), default="official", server_default="official", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    documents: Mapped[list["KnowledgeDocument"]] = relationship(
        "KnowledgeDocument",
        back_populates="source",
        cascade="all, delete-orphan",
    )


class KnowledgeDocument(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Versioned, temporally bounded document inside the shared financial knowledge base."""

    __tablename__ = "knowledge_documents"
    __table_args__ = (
        Index("ix_knowledge_docs_cat_current", "category", "is_current", "jurisdiction"),
        Index("ix_knowledge_docs_effective", "effective_from", "effective_until"),
        UniqueConstraint("source_id", "title", "version", name="uq_knowledge_docs_src_title_ver"),
        CheckConstraint(
            "status IN ('active', 'superseded', 'archived', 'draft')",
            name="knowledge_doc_status_valid",
        ),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(
        String(32), default="IN", server_default="IN", nullable=False
    )
    version: Mapped[str] = mapped_column(
        String(48), default="1.0", server_default="1.0", nullable=False
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    language: Mapped[str] = mapped_column(
        String(16), default="en", server_default="en", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_documents.id", ondelete="SET NULL"),
        nullable=True,
    )

    source: Mapped["KnowledgeSource"] = relationship("KnowledgeSource", back_populates="documents")
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        "DocumentChunk",
        back_populates="document",
        cascade="all, delete-orphan",
    )


class DocumentChunk(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Parent-child hierarchical chunks & embeddings for shared financial knowledge."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        Index("ix_doc_chunks_doc_level_idx", "knowledge_document_id", "chunk_level", "chunk_index"),
        Index("ix_doc_chunks_parent", "parent_chunk_id"),
        CheckConstraint("chunk_level IN ('parent', 'child')", name="doc_chunk_level_valid"),
    )

    knowledge_document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    parent_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("document_chunks.id", ondelete="CASCADE"),
        nullable=True,
    )
    chunk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    section_title: Mapped[str | None] = mapped_column(String(240), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(
        EmbeddingVector(DEFAULT_VECTOR_DIM), nullable=True
    )
    embedding_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    embedding_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    document: Mapped["KnowledgeDocument"] = relationship(
        "KnowledgeDocument", back_populates="chunks"
    )


class UserDocument(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Strictly private user-uploaded financial document (receipt, bill, statement, PDF)."""

    __tablename__ = "user_documents"
    __table_args__ = (
        Index("ix_user_docs_user_created", "user_id", "created_at"),
        Index("ix_user_docs_user_hash_deleted", "user_id", "sha256_hash", "is_deleted"),
        Index("ix_user_docs_user_status", "user_id", "ocr_status", "indexing_status"),
        CheckConstraint(
            "ocr_status IN ('pending', 'processing', 'completed', 'failed')",
            name="user_doc_ocr_status_valid",
        ),
        CheckConstraint(
            "indexing_status IN ('pending', 'processing', 'completed', 'failed', 'retrying')",
            name="user_doc_indexing_status_valid",
        ),
        CheckConstraint(
            "document_type IN ("
            "'receipt', 'bill', 'invoice', 'bank_statement', 'credit_card_statement', "
            "'loan_statement', 'investment_statement', 'tax_document', 'other'"
            ")",
            name="user_doc_type_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    original_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(16), nullable=False)
    document_type: Mapped[str] = mapped_column(
        String(48), default="other", server_default="other", nullable=False
    )
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    storage_provider: Mapped[str] = mapped_column(
        String(32), default="local", server_default="local", nullable=False
    )
    ocr_status: Mapped[str] = mapped_column(
        String(24), default="pending", server_default="pending", nullable=False
    )
    indexing_status: Mapped[str] = mapped_column(
        String(24), default="pending", server_default="pending", nullable=False
    )
    page_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    language: Mapped[str] = mapped_column(
        String(16), default="en", server_default="en", nullable=False
    )
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    sanitized_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    chunks: Mapped[list["UserDocumentChunk"]] = relationship(
        "UserDocumentChunk",
        back_populates="document",
        cascade="all, delete-orphan",
    )
    extractions: Mapped[list["DocumentExtraction"]] = relationship(
        "DocumentExtraction",
        back_populates="document",
        cascade="all, delete-orphan",
    )


class UserDocumentChunk(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Owner-isolated vector & FTS chunks for private user documents."""

    __tablename__ = "user_document_chunks"
    __table_args__ = (
        Index("ix_user_doc_chunks_user_doc_lvl", "user_id", "user_document_id", "chunk_level"),
        Index("ix_user_doc_chunks_parent", "parent_chunk_id"),
        CheckConstraint("chunk_level IN ('parent', 'child')", name="user_doc_chunk_level_valid"),
    )

    user_document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_documents.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    parent_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_document_chunks.id", ondelete="CASCADE"),
        nullable=True,
    )
    chunk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    section_title: Mapped[str | None] = mapped_column(String(240), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(
        EmbeddingVector(DEFAULT_VECTOR_DIM), nullable=True
    )
    embedding_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    embedding_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    document: Mapped["UserDocument"] = relationship("UserDocument", back_populates="chunks")


class DocumentExtraction(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Structured OCR/layout financial extraction & human review record for UserDocument."""

    __tablename__ = "document_extractions"
    __table_args__ = (
        Index("ix_doc_extractions_user_doc", "user_id", "user_document_id", "created_at"),
        CheckConstraint(
            "review_status IN ('pending_review', 'reviewed', 'approved', 'rejected')",
            name="doc_extraction_review_status_valid",
        ),
    )

    user_document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_documents.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    extraction_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    document_type: Mapped[str] = mapped_column(String(48), nullable=False)

    merchant_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    transaction_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    subtotal_amount: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    tax_amount: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    discount_amount: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    total_amount: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    payment_method: Mapped[str | None] = mapped_column(String(64), nullable=True)
    account_hint: Mapped[str | None] = mapped_column(String(100), nullable=True)
    invoice_number: Mapped[str | None] = mapped_column(String(120), nullable=True)

    line_items_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    structured_payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    field_confidences_json: Mapped[dict[str, float]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    reconciliation_warnings_json: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    overall_confidence: Mapped[Decimal] = mapped_column(
        Numeric(precision=5, scale=4, asdecimal=True),
        default=Decimal("0.0000"),
        server_default="0.0000",
        nullable=False,
    )

    review_status: Mapped[str] = mapped_column(
        String(24), default="pending_review", server_default="pending_review", nullable=False
    )
    reviewed_by_user_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    user_corrected_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    proposed_action_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ai_proposed_actions.id", ondelete="SET NULL"),
        nullable=True,
    )

    document: Mapped["UserDocument"] = relationship("UserDocument", back_populates="extractions")


class IngestionJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Async ingestion/OCR/embedding job status and retry tracker."""

    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        Index("ix_ingestion_jobs_user_status", "user_id", "status", "created_at"),
        Index("ix_ingestion_jobs_user_doc", "user_document_id", "created_at"),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'retrying')",
            name="ingestion_job_status_valid",
        ),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    user_document_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_documents.id", ondelete="CASCADE"),
        nullable=True,
    )
    knowledge_document_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
        nullable=True,
    )
    job_type: Mapped[str] = mapped_column(String(48), nullable=False)
    queue_name: Mapped[str] = mapped_column(
        String(64),
        default="document_ingestion",
        server_default="document_ingestion",
        nullable=False,
    )
    celery_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), default="queued", server_default="queued", nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, default=3, server_default="3", nullable=False
    )
    stage: Mapped[str] = mapped_column(
        String(48), default="queued", server_default="queued", nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class RetrievalAudit(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Observability and citation audit trace for hybrid RAG queries."""

    __tablename__ = "retrieval_audits"
    __table_args__ = (
        Index("ix_retrieval_audits_user_created", "user_id", "created_at"),
        CheckConstraint(
            "corpus_scope IN ('shared_knowledge', 'private_documents', 'combined')",
            name="retrieval_audit_scope_valid",
        ),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    rewritten_queries_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    corpus_scope: Mapped[str] = mapped_column(String(32), nullable=False)
    filters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    dense_hits_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    sparse_hits_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    reranked_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    selected_chunk_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    citations_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    confidence_score: Mapped[Decimal] = mapped_column(
        Numeric(precision=5, scale=4, asdecimal=True),
        default=Decimal("0.0000"),
        server_default="0.0000",
        nullable=False,
    )
    self_rag_attempts: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    cache_hit: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="completed", server_default="completed", nullable=False
    )

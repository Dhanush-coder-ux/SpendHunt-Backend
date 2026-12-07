"""Add Milestone 7 pgvector RAG, shared knowledge, private documents, OCR, and audit tables.

Revision ID: 0007_rag_and_multimodal_ocr
Revises: 0006_ai_intelligence_layer
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.modules.rag.models import DEFAULT_VECTOR_DIM, EmbeddingVector

revision: str = "0007_rag_and_multimodal_ocr"
down_revision: str | Sequence[str] | None = "0006_ai_intelligence_layer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    """Enable pgvector, create RAG/OCR schema + HNSW/GIN indexes, extend notifications."""
    if _is_postgresql():
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "knowledge_sources",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("source_type", sa.String(length=48), nullable=False),
        sa.Column("authority", sa.String(length=160), nullable=False),
        sa.Column("base_url", sa.String(length=1024), nullable=True),
        sa.Column("jurisdiction", sa.String(length=32), server_default="IN", nullable=False),
        sa.Column("trust_tier", sa.String(length=32), server_default="official", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "source_type IN ("
            "'rbi', 'sebi', 'income_tax', 'nps', 'pf_ppf', 'curated_guide', 'policy', 'glossary'"
            ")",
            name=op.f("ck_knowledge_sources_knowledge_source_type_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_sources")),
        sa.UniqueConstraint("name", "jurisdiction", name="uq_knowledge_sources_name_jur"),
    )
    op.create_index(
        "ix_knowledge_sources_type_active",
        "knowledge_sources",
        ["source_type", "is_active"],
        unique=False,
    )

    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("source_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("jurisdiction", sa.String(length=32), server_default="IN", nullable=False),
        sa.Column("version", sa.String(length=48), server_default="1.0", nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_until", sa.Date(), nullable=True),
        sa.Column("source_uri", sa.String(length=1024), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("language", sa.String(length=16), server_default="en", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("superseded_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('active', 'superseded', 'archived', 'draft')",
            name=op.f("ck_knowledge_documents_knowledge_doc_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["knowledge_sources.id"],
            name=op.f("fk_knowledge_documents_source_id_knowledge_sources"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by_id"],
            ["knowledge_documents.id"],
            name=op.f("fk_knowledge_documents_superseded_by_id_knowledge_documents"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_documents")),
        sa.UniqueConstraint("source_id", "title", "version", name="uq_knowledge_docs_src_title_ver"),
    )
    op.create_index(
        "ix_knowledge_docs_cat_current",
        "knowledge_documents",
        ["category", "is_current", "jurisdiction"],
        unique=False,
    )
    op.create_index(
        "ix_knowledge_docs_effective",
        "knowledge_documents",
        ["effective_from", "effective_until"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_documents_content_hash"),
        "knowledge_documents",
        ["content_hash"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knowledge_documents_source_id"),
        "knowledge_documents",
        ["source_id"],
        unique=False,
    )

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("knowledge_document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("parent_chunk_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("chunk_level", sa.String(length=16), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("section_title", sa.String(length=240), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("char_start", sa.Integer(), server_default="0", nullable=False),
        sa.Column("char_end", sa.Integer(), server_default="0", nullable=False),
        sa.Column("embedding", EmbeddingVector(DEFAULT_VECTOR_DIM), nullable=True),
        sa.Column("embedding_model", sa.String(length=120), nullable=True),
        sa.Column("embedding_version", sa.String(length=32), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "chunk_level IN ('parent', 'child')",
            name=op.f("ck_document_chunks_doc_chunk_level_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_document_id"],
            ["knowledge_documents.id"],
            name=op.f("fk_document_chunks_knowledge_document_id_knowledge_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_chunk_id"],
            ["document_chunks.id"],
            name=op.f("fk_document_chunks_parent_chunk_id_document_chunks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_chunks")),
    )
    op.create_index(
        "ix_doc_chunks_doc_level_idx",
        "document_chunks",
        ["knowledge_document_id", "chunk_level", "chunk_index"],
        unique=False,
    )
    op.create_index(
        "ix_doc_chunks_parent",
        "document_chunks",
        ["parent_chunk_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_chunks_knowledge_document_id"),
        "document_chunks",
        ["knowledge_document_id"],
        unique=False,
    )

    op.create_table(
        "user_documents",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("original_file_name", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("file_extension", sa.String(length=16), nullable=False),
        sa.Column("document_type", sa.String(length=48), server_default="other", nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_uri", sa.String(length=1024), nullable=False),
        sa.Column("storage_provider", sa.String(length=32), server_default="local", nullable=False),
        sa.Column("ocr_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("indexing_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("page_count", sa.Integer(), server_default="1", nullable=False),
        sa.Column("language", sa.String(length=16), server_default="en", nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("sanitized_text", sa.Text(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "ocr_status IN ('pending', 'processing', 'completed', 'failed')",
            name=op.f("ck_user_documents_user_doc_ocr_status_valid"),
        ),
        sa.CheckConstraint(
            "indexing_status IN ('pending', 'processing', 'completed', 'failed', 'retrying')",
            name=op.f("ck_user_documents_user_doc_indexing_status_valid"),
        ),
        sa.CheckConstraint(
            "document_type IN ("
            "'receipt', 'bill', 'invoice', 'bank_statement', 'credit_card_statement', "
            "'loan_statement', 'investment_statement', 'tax_document', 'other'"
            ")",
            name=op.f("ck_user_documents_user_doc_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_documents_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_documents")),
    )
    op.create_index(
        "ix_user_docs_user_created", "user_documents", ["user_id", "created_at"], unique=False
    )
    op.create_index(
        "ix_user_docs_user_hash_deleted",
        "user_documents",
        ["user_id", "sha256_hash", "is_deleted"],
        unique=False,
    )
    op.create_index(
        "ix_user_docs_user_status",
        "user_documents",
        ["user_id", "ocr_status", "indexing_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_documents_sha256_hash"), "user_documents", ["sha256_hash"], unique=False
    )
    op.create_index(op.f("ix_user_documents_user_id"), "user_documents", ["user_id"], unique=False)

    op.create_table(
        "user_document_chunks",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("parent_chunk_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("chunk_level", sa.String(length=16), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("section_title", sa.String(length=240), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("char_start", sa.Integer(), server_default="0", nullable=False),
        sa.Column("char_end", sa.Integer(), server_default="0", nullable=False),
        sa.Column("embedding", EmbeddingVector(DEFAULT_VECTOR_DIM), nullable=True),
        sa.Column("embedding_model", sa.String(length=120), nullable=True),
        sa.Column("embedding_version", sa.String(length=32), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "chunk_level IN ('parent', 'child')",
            name=op.f("ck_user_document_chunks_user_doc_chunk_level_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["parent_chunk_id"],
            ["user_document_chunks.id"],
            name=op.f("fk_user_document_chunks_parent_chunk_id_user_document_chunks"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_document_id"],
            ["user_documents.id"],
            name=op.f("fk_user_document_chunks_user_document_id_user_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_document_chunks_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_document_chunks")),
    )
    op.create_index(
        "ix_user_doc_chunks_parent", "user_document_chunks", ["parent_chunk_id"], unique=False
    )
    op.create_index(
        "ix_user_doc_chunks_user_doc_lvl",
        "user_document_chunks",
        ["user_id", "user_document_id", "chunk_level"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_document_chunks_user_document_id"),
        "user_document_chunks",
        ["user_document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_document_chunks_user_id"),
        "user_document_chunks",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "document_extractions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("extraction_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("provider_name", sa.String(length=64), nullable=False),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column("document_type", sa.String(length=48), nullable=False),
        sa.Column("merchant_name", sa.String(length=200), nullable=True),
        sa.Column("transaction_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("subtotal_amount", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("tax_amount", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("discount_amount", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("total_amount", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("payment_method", sa.String(length=64), nullable=True),
        sa.Column("account_hint", sa.String(length=100), nullable=True),
        sa.Column("invoice_number", sa.String(length=120), nullable=True),
        sa.Column("line_items_json", sa.JSON(), nullable=False),
        sa.Column("structured_payload_json", sa.JSON(), nullable=False),
        sa.Column("field_confidences_json", sa.JSON(), nullable=False),
        sa.Column("reconciliation_warnings_json", sa.JSON(), nullable=False),
        sa.Column(
            "overall_confidence",
            sa.Numeric(precision=5, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column(
            "review_status",
            sa.String(length=24),
            server_default="pending_review",
            nullable=False,
        ),
        sa.Column("reviewed_by_user_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_corrected_json", sa.JSON(), nullable=True),
        sa.Column("proposed_action_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "review_status IN ('pending_review', 'reviewed', 'approved', 'rejected')",
            name=op.f("ck_document_extractions_doc_extraction_review_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["proposed_action_id"],
            ["ai_proposed_actions.id"],
            name=op.f("fk_document_extractions_proposed_action_id_ai_proposed_actions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_document_id"],
            ["user_documents.id"],
            name=op.f("fk_document_extractions_user_document_id_user_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_document_extractions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_extractions")),
    )
    op.create_index(
        "ix_doc_extractions_user_doc",
        "document_extractions",
        ["user_id", "user_document_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_extractions_user_document_id"),
        "document_extractions",
        ["user_document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_extractions_user_id"),
        "document_extractions",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("user_document_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("knowledge_document_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("job_type", sa.String(length=48), nullable=False),
        sa.Column(
            "queue_name",
            sa.String(length=64),
            server_default="document_ingestion",
            nullable=False,
        ),
        sa.Column("celery_task_id", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="queued", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("stage", sa.String(length=48), server_default="queued", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'retrying')",
            name=op.f("ck_ingestion_jobs_ingestion_job_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_document_id"],
            ["knowledge_documents.id"],
            name=op.f("fk_ingestion_jobs_knowledge_document_id_knowledge_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_document_id"],
            ["user_documents.id"],
            name=op.f("fk_ingestion_jobs_user_document_id_user_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_ingestion_jobs_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingestion_jobs")),
    )
    op.create_index(
        "ix_ingestion_jobs_user_doc",
        "ingestion_jobs",
        ["user_document_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_ingestion_jobs_user_status",
        "ingestion_jobs",
        ["user_id", "status", "created_at"],
        unique=False,
    )
    op.create_index(op.f("ix_ingestion_jobs_user_id"), "ingestion_jobs", ["user_id"], unique=False)

    op.create_table(
        "retrieval_audits",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("rewritten_queries_json", sa.JSON(), nullable=False),
        sa.Column("corpus_scope", sa.String(length=32), nullable=False),
        sa.Column("filters_json", sa.JSON(), nullable=False),
        sa.Column("dense_hits_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("sparse_hits_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("reranked_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("selected_chunk_ids_json", sa.JSON(), nullable=False),
        sa.Column("citations_json", sa.JSON(), nullable=False),
        sa.Column(
            "confidence_score",
            sa.Numeric(precision=5, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column("self_rag_attempts", sa.Integer(), server_default="1", nullable=False),
        sa.Column("cache_hit", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("latency_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=32), server_default="completed", nullable=False),
        sa.CheckConstraint(
            "corpus_scope IN ('shared_knowledge', 'private_documents', 'combined')",
            name=op.f("ck_retrieval_audits_retrieval_audit_scope_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["ai_conversations.id"],
            name=op.f("fk_retrieval_audits_conversation_id_ai_conversations"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_retrieval_audits_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_retrieval_audits")),
    )
    op.create_index(
        "ix_retrieval_audits_user_created",
        "retrieval_audits",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_retrieval_audits_user_id"), "retrieval_audits", ["user_id"], unique=False
    )

    if _is_postgresql():
        op.execute(
            "CREATE INDEX ix_document_chunks_embedding_hnsw "
            "ON document_chunks USING hnsw (embedding vector_cosine_ops) "
            "WITH (m = 16, ef_construction = 64)"
        )
        op.execute(
            "CREATE INDEX ix_user_document_chunks_embedding_hnsw "
            "ON user_document_chunks USING hnsw (embedding vector_cosine_ops) "
            "WITH (m = 16, ef_construction = 64)"
        )
        op.execute(
            "CREATE INDEX ix_document_chunks_fts_gin "
            "ON document_chunks USING gin (to_tsvector('english', content))"
        )
        op.execute(
            "CREATE INDEX ix_user_document_chunks_fts_gin "
            "ON user_document_chunks USING gin (to_tsvector('english', content))"
        )
        op.drop_constraint(
            op.f("ck_notifications_notification_event_type_valid"),
            "notifications",
            type_="check",
        )
        op.create_check_constraint(
            op.f("ck_notifications_notification_event_type_valid"),
            "notifications",
            "event_type IN ("
            "'budget_threshold_reached', 'budget_exceeded', "
            "'savings_milestone_reached', 'loan_payment_upcoming', "
            "'loan_payment_overdue', 'subscription_renewal_upcoming', "
            "'recurring_payment_due', 'investment_valuation_updated', "
            "'document_processed', 'document_processing_failed'"
            ")",
        )


def downgrade() -> None:
    """Drop Milestone 7 indexes and tables in clean reverse dependency order."""
    if _is_postgresql():
        op.drop_constraint(
            op.f("ck_notifications_notification_event_type_valid"),
            "notifications",
            type_="check",
        )
        op.create_check_constraint(
            op.f("ck_notifications_notification_event_type_valid"),
            "notifications",
            "event_type IN ("
            "'budget_threshold_reached', 'budget_exceeded', "
            "'savings_milestone_reached', 'loan_payment_upcoming', "
            "'loan_payment_overdue', 'subscription_renewal_upcoming', "
            "'recurring_payment_due', 'investment_valuation_updated'"
            ")",
        )
        op.execute("DROP INDEX IF EXISTS ix_user_document_chunks_fts_gin")
        op.execute("DROP INDEX IF EXISTS ix_document_chunks_fts_gin")
        op.execute("DROP INDEX IF EXISTS ix_user_document_chunks_embedding_hnsw")
        op.execute("DROP INDEX IF EXISTS ix_document_chunks_embedding_hnsw")

    op.drop_table("retrieval_audits")
    op.drop_table("ingestion_jobs")
    op.drop_table("document_extractions")
    op.drop_table("user_document_chunks")
    op.drop_table("user_documents")
    op.drop_table("document_chunks")
    op.drop_table("knowledge_documents")
    op.drop_table("knowledge_sources")

"""Document lifecycle, async OCR/chunking/embedding pipeline, and HITL proposal service."""

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.constants import MONEY_QUANTIZE
from app.core.logging import get_logger
from app.integrations.storage.documents import (
    DocumentStorageProvider,
    get_document_storage_provider,
)
from app.modules.ai.approval_service import AIApprovalService
from app.modules.ai.conversation_service import AIConversationService
from app.modules.audit.service import AuditService
from app.modules.notifications.repository import NotificationRepository
from app.modules.rag.cache import RAGCacheService
from app.modules.rag.embeddings.base import EmbeddingProvider
from app.modules.rag.embeddings.providers import get_embedding_provider
from app.modules.rag.exceptions import (
    DocumentNotFoundError,
    DocumentQuotaExceededError,
    ExtractionNotFoundError,
    IngestionJobNotFoundError,
    KnowledgeDocumentNotFoundError,
    KnowledgeSourceConflictError,
)
from app.modules.rag.ingestion.chunker import chunk_document_hierarchical
from app.modules.rag.ingestion.extractors.document_extractor import extract_document_content
from app.modules.rag.ingestion.extractors.financial_extractor import (
    extract_structured_financial_fields,
)
from app.modules.rag.ingestion.ocr.base import OCRProvider
from app.modules.rag.ingestion.ocr.gemini_vision import get_ocr_provider
from app.modules.rag.knowledge_seed import DEFAULT_INDIA_KNOWLEDGE_CORPUS
from app.modules.rag.models import (
    DocumentChunk,
    DocumentExtraction,
    IngestionJob,
    KnowledgeDocument,
    KnowledgeSource,
    UserDocument,
    UserDocumentChunk,
)
from app.modules.rag.repository import RAGRepository
from app.modules.rag.schemas import (
    DocumentTransactionProposalResponse,
    DocumentTypeLiteral,
    DocumentUploadResponse,
    ExtractionReviewRequest,
    KnowledgeSourceCreateRequest,
    ProposeTransactionFromDocumentRequest,
)
from app.modules.rag.validation import validate_uploaded_document

logger = get_logger(__name__)


def _default_enqueue_document_job(
    job_id: UUID, user_document_id: UUID, user_id: UUID, queue: str
) -> str | None:
    """Enqueue Celery document ingestion task safely if broker is available."""
    try:
        from app.workers.tasks.rag_tasks import ingest_user_document_task

        async_res = ingest_user_document_task.apply_async(
            kwargs={
                "job_id": str(job_id),
                "user_document_id": str(user_document_id),
                "user_id": str(user_id),
            },
            queue=queue,
        )
        return str(async_res.id) if async_res and async_res.id else None
    except Exception as exc:
        logger.debug("celery_enqueue_skipped", extra={"error_type": type(exc).__name__})
        return None


class DocumentIngestionService:
    """Orchestrates validated upload, deduplication, OCR, chunking, embedding, and review."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        settings: Settings | None = None,
        storage: DocumentStorageProvider | None = None,
        ocr_provider: OCRProvider | None = None,
        embedding_provider: EmbeddingProvider | None = None,
        redis_client: Redis | None = None,
        task_dispatcher: Callable[[UUID, UUID, UUID, str], str | None] | None = None,
    ) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._repo = RAGRepository(session)
        self._storage = storage or get_document_storage_provider(self._settings)
        self._ocr = ocr_provider or get_ocr_provider(self._settings)
        self._embeddings = embedding_provider or get_embedding_provider(self._settings)
        self._cache = RAGCacheService(
            redis_client, ttl_seconds=self._settings.RAG_CACHE_TTL_SECONDS
        )
        self._audit = AuditService(session)
        self._notifications = NotificationRepository(session)
        self._dispatch = task_dispatcher or _default_enqueue_document_job

    async def upload_document(
        self,
        *,
        user_id: UUID,
        filename: str,
        content_type: str | None,
        content: bytes,
        document_type_hint: DocumentTypeLiteral | None = None,
        process_sync: bool = False,
    ) -> DocumentUploadResponse:
        """Validate upload, enforce quota, deduplicate by SHA-256, store, and queue/process."""
        validated = validate_uploaded_document(
            filename=filename,
            content_type=content_type,
            content=content,
            max_bytes=self._settings.MAX_DOCUMENT_UPLOAD_BYTES,
            max_pdf_pages=self._settings.MAX_PDF_PAGES,
        )

        # SHA-256 deduplication per user prevents redundant re-OCR & re-embedding
        existing = await self._repo.get_user_document_by_hash(
            user_id=user_id, sha256_hash=validated.sha256_hash
        )
        if existing is not None:
            latest_job = await self._repo.get_latest_job_for_document(
                user_id=user_id, document_id=existing.id
            )
            if latest_job is None:
                latest_job = await self._repo.create_ingestion_job(
                    IngestionJob(
                        user_id=user_id,
                        user_document_id=existing.id,
                        job_type="user_document_ingestion",
                        queue_name="document_ingestion",
                        status="completed" if existing.indexing_status == "completed" else "queued",
                        stage=existing.indexing_status,
                    )
                )
                await self._session.commit()
            return DocumentUploadResponse(
                document_id=existing.id,
                job_id=latest_job.id,
                file_name=existing.original_file_name,
                mime_type=existing.mime_type,
                document_type=existing.document_type,
                file_size_bytes=existing.file_size_bytes,
                sha256_hash=existing.sha256_hash,
                ocr_status=existing.ocr_status,
                indexing_status=existing.indexing_status,
                deduplicated=True,
                created_at=existing.created_at,
            )

        used_bytes = await self._repo.get_user_storage_usage_bytes(user_id)
        if used_bytes + validated.size_bytes > self._settings.USER_DOCUMENT_QUOTA_BYTES:
            raise DocumentQuotaExceededError(
                f"Uploading {validated.size_bytes} bytes exceeds your user storage quota."
            )

        doc_id = uuid.uuid4()
        stored = await self._storage.save_document(
            user_id=user_id,
            document_id=doc_id,
            extension=validated.extension,
            content=content,
            content_type=validated.canonical_mime_type,
        )

        doc = UserDocument(
            id=doc_id,
            user_id=user_id,
            file_name=stored.storage_key,
            original_file_name=validated.safe_original_name,
            mime_type=validated.canonical_mime_type,
            file_extension=validated.extension,
            document_type=document_type_hint or "other",
            file_size_bytes=validated.size_bytes,
            sha256_hash=validated.sha256_hash,
            storage_uri=stored.storage_uri,
            storage_provider=stored.provider,
            ocr_status="pending",
            indexing_status="pending",
            page_count=validated.page_count,
            metadata_json={"upload_hint": document_type_hint or "auto"},
        )
        await self._repo.create_user_document(doc)

        queue_name = (
            "ocr_processing"
            if validated.extension in {".jpg", ".jpeg", ".png", ".webp", ".heic"}
            else "document_ingestion"
        )
        job = await self._repo.create_ingestion_job(
            IngestionJob(
                user_id=user_id,
                user_document_id=doc.id,
                job_type="user_document_ingestion",
                queue_name=queue_name,
                status="queued",
                stage="queued",
            )
        )
        await self._audit.record(
            user_id=user_id,
            action="document.uploaded",
            entity_type="user_document",
            entity_id=doc.id,
            metadata={
                "mime_type": doc.mime_type,
                "size_bytes": doc.file_size_bytes,
                "sha256_prefix": doc.sha256_hash[:12],
            },
        )
        await self._session.commit()

        if process_sync:
            await self.process_user_document_pipeline(
                job_id=job.id, user_document_id=doc.id, user_id=user_id
            )
            await self._session.refresh(doc)
            await self._session.refresh(job)
        else:
            task_id = self._dispatch(job.id, doc.id, user_id, queue_name)
            if task_id:
                job.celery_task_id = task_id
                await self._session.commit()

        return DocumentUploadResponse(
            document_id=doc.id,
            job_id=job.id,
            file_name=doc.original_file_name,
            mime_type=doc.mime_type,
            document_type=doc.document_type,
            file_size_bytes=doc.file_size_bytes,
            sha256_hash=doc.sha256_hash,
            ocr_status=doc.ocr_status,
            indexing_status=doc.indexing_status,
            deduplicated=False,
            created_at=doc.created_at,
        )

    async def process_user_document_pipeline(
        self,
        *,
        job_id: UUID,
        user_document_id: UUID,
        user_id: UUID,
    ) -> IngestionJob:
        """Execute full OCR, structured extraction, sanitization, chunking, and indexing."""
        doc = await self._repo.get_user_document(document_id=user_document_id, user_id=user_id)
        if doc is None:
            raise DocumentNotFoundError()
        job = await self._repo.get_ingestion_job(job_id=job_id, user_id=user_id)
        if job is None:
            raise IngestionJobNotFoundError()

        job.status = "running"
        job.attempt_count += 1
        job.started_at = job.started_at or datetime.now(UTC)
        job.stage = "ocr_extraction"
        doc.ocr_status = "processing"
        doc.indexing_status = "processing"
        await self._session.flush()

        try:
            content_bytes = await self._storage.read_document(
                user_id=user_id, storage_uri=doc.storage_uri
            )
            if content_bytes is None:
                raise DocumentNotFoundError("Document binary missing from storage.")

            extracted = await extract_document_content(
                content=content_bytes,
                file_extension=doc.file_extension,
                mime_type=doc.mime_type,
                ocr_provider=self._ocr,
            )
            doc.extracted_text = extracted.raw_text
            doc.sanitized_text = extracted.sanitized_text
            doc.page_count = extracted.page_count
            doc.language = extracted.language
            doc.ocr_status = "completed"
            doc.metadata_json = {
                **(doc.metadata_json or {}),
                "pdf_classification": extracted.pdf_classification,
                "page_classifications": [p.page_classification for p in extracted.pages],
                "ocr_used": extracted.ocr_used,
                "extraction_provider": extracted.provider_name,
            }

            job.stage = "structured_extraction"
            structured = extract_structured_financial_fields(
                sanitized_text=extracted.sanitized_text,
                filename_hint=doc.original_file_name,
                base_ocr_confidence=extracted.average_confidence,
            )
            if doc.document_type == "other" and structured.document_type != "other":
                doc.document_type = structured.document_type

            prev_ext = await self._repo.get_latest_extraction(user_id=user_id, document_id=doc.id)
            next_ver = (prev_ext.extraction_version + 1) if prev_ext else 1

            extraction = DocumentExtraction(
                user_document_id=doc.id,
                user_id=user_id,
                extraction_version=next_ver,
                provider_name=extracted.provider_name,
                model_name=extracted.model_name,
                document_type=doc.document_type,
                merchant_name=structured.merchant_name,
                transaction_date=structured.transaction_date,
                due_date=structured.due_date,
                subtotal_amount=structured.subtotal_amount,
                tax_amount=structured.tax_amount,
                discount_amount=structured.discount_amount,
                total_amount=structured.total_amount,
                currency=structured.currency,
                payment_method=structured.payment_method,
                account_hint=structured.account_hint,
                invoice_number=structured.invoice_number,
                line_items_json=[
                    json.loads(item.model_dump_json()) for item in structured.line_items
                ],
                structured_payload_json=json.loads(structured.model_dump_json()),
                field_confidences_json=structured.field_confidences,
                reconciliation_warnings_json=list(
                    dict.fromkeys([*extracted.warnings, *structured.reconciliation_warnings])
                ),
                overall_confidence=structured.overall_confidence,
                review_status="pending_review",
            )
            await self._repo.create_extraction(extraction)

            job.stage = "chunking_and_embedding"
            orm_chunks: list[UserDocumentChunk] = []
            child_drafts_all: list[tuple[UserDocumentChunk, str]] = []

            summary_lines = [
                f"## Verified Financial Extraction Summary — {doc.original_file_name}",
                f"Document Type: {doc.document_type}",
                f"Currency: {structured.currency}",
            ]
            if structured.merchant_name:
                summary_lines.append(f"Merchant: {structured.merchant_name}")
            if structured.merchant_address:
                summary_lines.append(f"Merchant Address: {structured.merchant_address}")
            if structured.invoice_number:
                summary_lines.append(f"Invoice Number: {structured.invoice_number}")
            if structured.receipt_number and structured.receipt_number != structured.invoice_number:
                summary_lines.append(f"Receipt Number: {structured.receipt_number}")
            if structured.transaction_date:
                summary_lines.append(f"Transaction Date: {structured.transaction_date.isoformat()}")
            if structured.due_date:
                summary_lines.append(f"Due Date: {structured.due_date.isoformat()}")
            if structured.payment_method:
                summary_lines.append(f"Payment Method: {structured.payment_method}")
            if structured.subtotal_amount is not None:
                summary_lines.append(
                    f"Subtotal: {structured.currency} {structured.subtotal_amount}"
                )
            if structured.cgst_amount is not None:
                summary_lines.append(f"CGST: {structured.currency} {structured.cgst_amount}")
            if structured.sgst_amount is not None:
                summary_lines.append(f"SGST: {structured.currency} {structured.sgst_amount}")
            if structured.igst_amount is not None:
                summary_lines.append(f"IGST: {structured.currency} {structured.igst_amount}")
            if structured.total_tax_amount is not None:
                summary_lines.append(
                    f"Total Tax: {structured.currency} {structured.total_tax_amount}"
                )
            if structured.discount_amount is not None:
                summary_lines.append(
                    f"Discount: {structured.currency} {structured.discount_amount}"
                )
            if structured.total_amount is not None:
                summary_lines.append(
                    f"Grand Total / Invoice Total: {structured.currency} {structured.total_amount}"
                )
            if structured.line_items:
                items_desc = "; ".join(
                    f"{it.description} (Qty: {it.quantity}, "
                    f"Total: {structured.currency} {it.line_total})"
                    for it in structured.line_items[:12]
                )
                summary_lines.append(f"Line Items: {items_desc}")
            if len(summary_lines) > 3:
                sum_text = "\n".join(summary_lines)
                sum_parents, sum_children = chunk_document_hierarchical(
                    text=sum_text, page_number=1
                )
                sum_parent_ids: dict[int, UUID] = {}
                for sp in sum_parents:
                    pid = uuid.uuid4()
                    sum_parent_ids[sp.chunk_index] = pid
                    orm_chunks.append(
                        UserDocumentChunk(
                            id=pid,
                            user_document_id=doc.id,
                            user_id=user_id,
                            parent_chunk_id=None,
                            chunk_level="parent",
                            chunk_index=len(orm_chunks),
                            section_title=sp.section_title or "Verified Financial Summary",
                            page_number=1,
                            content=sp.content,
                            token_count=sp.token_count,
                            char_start=sp.char_start,
                            char_end=sp.char_end,
                            metadata_json={"kind": "structured_summary"},
                        )
                    )
                for sc in sum_children:
                    cid = uuid.uuid4()
                    parent_uuid = (
                        sum_parent_ids.get(sc.parent_index) if sc.parent_index is not None else None
                    )
                    c_orm = UserDocumentChunk(
                        id=cid,
                        user_document_id=doc.id,
                        user_id=user_id,
                        parent_chunk_id=parent_uuid,
                        chunk_level="child",
                        chunk_index=len(child_drafts_all),
                        section_title=sc.section_title or "Verified Financial Summary",
                        page_number=1,
                        content=sc.content,
                        token_count=sc.token_count,
                        char_start=sc.char_start,
                        char_end=sc.char_end,
                        embedding_model=self._embeddings.model_name,
                        embedding_version=self._embeddings.embedding_version,
                        metadata_json={"kind": "structured_summary"},
                    )
                    orm_chunks.append(c_orm)
                    child_drafts_all.append((c_orm, sc.content))

            for page in extracted.pages:
                if not page.sanitized_text.strip():
                    continue
                parents, children = chunk_document_hierarchical(
                    text=page.sanitized_text, page_number=page.page_number
                )
                parent_id_by_idx: dict[int, UUID] = {}
                for p in parents:
                    pid = uuid.uuid4()
                    parent_id_by_idx[p.chunk_index] = pid
                    orm_chunks.append(
                        UserDocumentChunk(
                            id=pid,
                            user_document_id=doc.id,
                            user_id=user_id,
                            parent_chunk_id=None,
                            chunk_level="parent",
                            chunk_index=len(orm_chunks),
                            section_title=p.section_title,
                            page_number=p.page_number,
                            content=p.content,
                            token_count=p.token_count,
                            char_start=p.char_start,
                            char_end=p.char_end,
                            metadata_json=p.metadata_json,
                        )
                    )
                for c in children:
                    cid = uuid.uuid4()
                    parent_uuid = (
                        parent_id_by_idx.get(c.parent_index) if c.parent_index is not None else None
                    )
                    c_orm = UserDocumentChunk(
                        id=cid,
                        user_document_id=doc.id,
                        user_id=user_id,
                        parent_chunk_id=parent_uuid,
                        chunk_level="child",
                        chunk_index=len(child_drafts_all),
                        section_title=c.section_title,
                        page_number=c.page_number,
                        content=c.content,
                        token_count=c.token_count,
                        char_start=c.char_start,
                        char_end=c.char_end,
                        embedding_model=self._embeddings.model_name,
                        embedding_version=self._embeddings.embedding_version,
                        metadata_json=c.metadata_json,
                    )
                    orm_chunks.append(c_orm)
                    child_drafts_all.append((c_orm, c.content))

            if child_drafts_all:
                vectors = await self._embeddings.embed_documents(
                    [txt for _, txt in child_drafts_all]
                )
                for (c_orm, _), vec in zip(child_drafts_all, vectors, strict=True):
                    c_orm.embedding = vec

            await self._repo.replace_user_chunks(
                user_id=user_id, user_document_id=doc.id, chunks=orm_chunks
            )

            doc.indexing_status = "completed"
            job.status = "completed"
            job.stage = "completed"
            job.completed_at = datetime.now(UTC)
            job.error_message = None
            job.metrics_json = {
                "page_count": doc.page_count,
                "child_chunks": len(child_drafts_all),
                "total_chunks": len(orm_chunks),
                "ocr_used": extracted.ocr_used,
                "pdf_classification": extracted.pdf_classification,
                "overall_confidence": str(structured.overall_confidence),
            }

            await self._notifications.create_idempotent(
                user_id=user_id,
                title=f"Document processed: {doc.original_file_name}",
                message=(
                    f"Extracted {len(child_drafts_all)} searchable sections "
                    f"({doc.document_type}). Review extracted amounts before posting."
                ),
                category="documents",
                event_type="document_processed",
                dedupe_key=f"doc_processed:{doc.id}:v{next_ver}",
                entity_type="user_document",
                entity_id=doc.id,
                action_route=f"/documents/{doc.id}",
            )
            await self._audit.record(
                user_id=user_id,
                action="document.indexed",
                entity_type="user_document",
                entity_id=doc.id,
                metadata=job.metrics_json,
            )
            await self._session.commit()
            await self._cache.bump_user_epoch(user_id)
            return job

        except Exception as exc:
            doc.ocr_status = "failed" if doc.ocr_status == "processing" else doc.ocr_status
            doc.indexing_status = "failed"
            job.status = "failed"
            job.stage = "failed"
            job.error_message = str(exc)[:1000]
            job.completed_at = datetime.now(UTC)
            await self._notifications.create_idempotent(
                user_id=user_id,
                title=f"Document processing failed: {doc.original_file_name}",
                message="Please retry processing or upload a clearer image/PDF.",
                category="documents",
                event_type="document_processing_failed",
                dedupe_key=f"doc_failed:{job.id}",
                entity_type="user_document",
                entity_id=doc.id,
                action_route=f"/documents/{doc.id}",
            )
            await self._session.commit()
            raise

    async def trigger_reprocess(
        self, *, user_id: UUID, document_id: UUID, process_sync: bool = True
    ) -> IngestionJob:
        """Create a reprocessing job for an existing private document."""
        doc = await self._repo.get_user_document(document_id=document_id, user_id=user_id)
        if doc is None:
            raise DocumentNotFoundError()
        job = await self._repo.create_ingestion_job(
            IngestionJob(
                user_id=user_id,
                user_document_id=doc.id,
                job_type="user_document_reprocess",
                queue_name="document_ingestion",
                status="queued",
                stage="queued",
            )
        )
        await self._session.commit()
        if process_sync:
            return await self.process_user_document_pipeline(
                job_id=job.id, user_document_id=doc.id, user_id=user_id
            )
        task_id = self._dispatch(job.id, doc.id, user_id, "document_ingestion")
        if task_id:
            job.celery_task_id = task_id
            await self._session.commit()
        return job

    async def delete_user_document(self, *, user_id: UUID, document_id: UUID) -> None:
        """Delete user document binary, chunks, extractions, and invalidate RAG cache."""
        doc = await self._repo.delete_user_document_cascade(
            user_id=user_id, document_id=document_id
        )
        if doc is None:
            raise DocumentNotFoundError()
        await self._storage.delete_document(user_id=user_id, storage_uri=doc.storage_uri)
        await self._audit.record(
            user_id=user_id,
            action="document.deleted",
            entity_type="user_document",
            entity_id=document_id,
        )
        await self._session.commit()
        await self._cache.bump_user_epoch(user_id)

    async def review_extraction(
        self,
        *,
        user_id: UUID,
        document_id: UUID,
        payload: ExtractionReviewRequest,
    ) -> DocumentExtraction:
        """Apply human corrections & confirmation status to latest extraction."""
        ext = await self._repo.get_latest_extraction(user_id=user_id, document_id=document_id)
        if ext is None:
            raise ExtractionNotFoundError()

        corrections: dict[str, Any] = {}
        if payload.merchant_name is not None:
            ext.merchant_name = payload.merchant_name.strip()
            corrections["merchant_name"] = ext.merchant_name
        if payload.transaction_date is not None:
            ext.transaction_date = payload.transaction_date
            corrections["transaction_date"] = ext.transaction_date.isoformat()
        if payload.total_amount is not None:
            ext.total_amount = payload.total_amount.quantize(MONEY_QUANTIZE)
            corrections["total_amount"] = str(ext.total_amount)
        if payload.tax_amount is not None:
            ext.tax_amount = payload.tax_amount.quantize(MONEY_QUANTIZE)
            corrections["tax_amount"] = str(ext.tax_amount)
        if payload.currency is not None:
            ext.currency = payload.currency.upper()
            corrections["currency"] = ext.currency
        if payload.invoice_number is not None:
            ext.invoice_number = payload.invoice_number.strip()
            corrections["invoice_number"] = ext.invoice_number
        if payload.notes is not None:
            corrections["notes"] = payload.notes

        ext.review_status = payload.review_status
        ext.reviewed_by_user_at = datetime.now(UTC)
        if corrections:
            ext.user_corrected_json = {**(ext.user_corrected_json or {}), **corrections}

        await self._audit.record(
            user_id=user_id,
            action="document.extraction_reviewed",
            entity_type="document_extraction",
            entity_id=ext.id,
            metadata={"review_status": ext.review_status, "corrected_fields": list(corrections)},
        )
        await self._session.commit()
        await self._session.refresh(ext)
        return ext

    async def propose_transaction_from_extraction(
        self,
        *,
        user_id: UUID,
        document_id: UUID,
        payload: ProposeTransactionFromDocumentRequest,
    ) -> DocumentTransactionProposalResponse:
        """Create an HITL AIProposedAction from extracted receipt/bill — NEVER auto-posts."""
        doc = await self._repo.get_user_document(document_id=document_id, user_id=user_id)
        if doc is None:
            raise DocumentNotFoundError()
        ext = await self._repo.get_latest_extraction(user_id=user_id, document_id=document_id)
        if ext is None:
            raise ExtractionNotFoundError()

        amount = payload.amount_override or ext.total_amount
        if amount is None or amount <= Decimal("0.00"):
            raise ExtractionNotFoundError(
                "No valid positive total amount found; please specify amount_override."
            )
        amount = amount.quantize(MONEY_QUANTIZE)

        eff_date = payload.transaction_date_override or ext.transaction_date
        tx_dt = (
            datetime.combine(eff_date, datetime.min.time(), tzinfo=UTC)
            if eff_date
            else datetime.now(UTC)
        )
        eff_merchant = payload.merchant_override or ext.merchant_name
        eff_currency = (payload.currency_override or ext.currency or "INR").upper()
        eff_ref = (
            payload.reference_number_override
            or ext.invoice_number
            or (ext.structured_payload_json or {}).get("receipt_number")
            or f"DOC-{str(doc.id)[:8].upper()}"
        )
        description = (
            payload.description_override
            or (f"{eff_merchant} ({doc.document_type})" if eff_merchant else doc.original_file_name)
        )[:255]

        # Build durable audit notes surviving independent document deletion
        audit_parts = [f"Source document: {doc.original_file_name} (ID: {doc.id})"]
        sp = ext.structured_payload_json or {}
        if sp.get("total_tax_amount") or ext.tax_amount:
            tax_note = sp.get("total_tax_amount") or ext.tax_amount
            audit_parts.append(f"Tax: {eff_currency} {tax_note}")
        if ext.subtotal_amount is not None:
            audit_parts.append(f"Subtotal: {eff_currency} {ext.subtotal_amount}")
        if payload.notes and payload.notes.strip():
            audit_parts.insert(0, payload.notes.strip())
        durable_notes = " | ".join(audit_parts)[:1800]

        conv_svc = AIConversationService(self._session)
        conv = await conv_svc.get_or_create_conversation(
            user_id=user_id,
            conversation_id=payload.conversation_id,
            initial_message=f"Receipt upload: {description}",
        )

        tx_payload: dict[str, Any] = {
            "account_id": str(payload.account_id),
            "transaction_type": payload.transaction_type,
            "amount": str(amount),
            "currency": eff_currency,
            "description": description,
            "merchant": eff_merchant,
            "category_id": str(payload.category_id) if payload.category_id else None,
            "transaction_date": tx_dt.isoformat(),
            "notes": durable_notes,
            "reference_number": str(eff_ref)[:100],
        }

        approval_svc = AIApprovalService(self._session)
        action = await approval_svc.create_proposal(
            user_id=user_id,
            conversation_id=conv.id,
            message_id=None,
            action_type="create_transaction",
            title=f"Record {payload.transaction_type}: {description[:60]}",
            description=(
                f"Proposed {payload.transaction_type} of {eff_currency} {amount} "
                f"from document '{doc.original_file_name}' (confidence {ext.overall_confidence})."
            ),
            payload_json=tx_payload,
        )
        ext.proposed_action_id = action.id
        await self._session.commit()

        return DocumentTransactionProposalResponse(
            proposed_action_id=action.id,
            conversation_id=conv.id,
            document_id=doc.id,
            extraction_id=ext.id,
            status=action.status,
            title=action.title,
            description=action.description,
            payload_json=action.payload_json,
        )

    # ------------------------------------------------------------------
    # Shared Financial Knowledge Base Indexing
    # ------------------------------------------------------------------

    async def upsert_and_index_knowledge_document(
        self,
        *,
        payload: KnowledgeSourceCreateRequest,
        admin_user_id: UUID | None = None,
    ) -> tuple[KnowledgeDocument, int]:
        """Admin-controlled creation/versioning & indexing of shared financial knowledge."""
        source = await self._repo.get_knowledge_source(
            name=payload.source_name, jurisdiction=payload.jurisdiction
        )
        if source is None:
            source = await self._repo.create_knowledge_source(
                KnowledgeSource(
                    name=payload.source_name,
                    source_type=payload.source_type,
                    authority=payload.authority,
                    base_url=payload.base_url,
                    jurisdiction=payload.jurisdiction,
                    trust_tier="official"
                    if payload.source_type in {"rbi", "sebi", "income_tax"}
                    else "curated",
                    is_active=True,
                )
            )

        existing = await self._repo.get_knowledge_document_by_key(
            source_id=source.id, title=payload.title, version=payload.version
        )
        content_hash = hashlib.sha256(payload.raw_text.encode("utf-8")).hexdigest()
        if existing is not None:
            raise KnowledgeSourceConflictError(
                f"Knowledge document '{payload.title}' version '{payload.version}' already exists."
            )

        doc = KnowledgeDocument(
            source_id=source.id,
            title=payload.title,
            category=payload.category,
            jurisdiction=payload.jurisdiction,
            version=payload.version,
            is_current=True,
            effective_from=payload.effective_from,
            effective_until=payload.effective_until,
            source_uri=payload.source_uri,
            content_hash=content_hash,
            language=payload.language,
            status="active",
            raw_text=payload.raw_text,
            metadata_json=payload.metadata_json,
        )
        self._session.add(doc)
        await self._session.flush()

        if payload.supersede_previous:
            await self._repo.mark_previous_versions_superseded(
                source_id=source.id, title=payload.title, new_document_id=doc.id
            )

        chunk_count = await self._index_knowledge_document_chunks(doc)
        if admin_user_id is not None:
            await self._audit.record(
                user_id=admin_user_id,
                action="knowledge_document.published",
                entity_type="knowledge_document",
                entity_id=doc.id,
                metadata={"version": doc.version, "chunk_count": chunk_count},
            )
        await self._session.commit()
        await self._cache.bump_shared_epoch()
        return doc, chunk_count

    async def _index_knowledge_document_chunks(self, doc: KnowledgeDocument) -> int:
        parents, children = chunk_document_hierarchical(text=doc.raw_text, page_number=1)
        orm_chunks: list[DocumentChunk] = []
        parent_map: dict[int, UUID] = {}
        for p in parents:
            pid = uuid.uuid4()
            parent_map[p.chunk_index] = pid
            orm_chunks.append(
                DocumentChunk(
                    id=pid,
                    knowledge_document_id=doc.id,
                    parent_chunk_id=None,
                    chunk_level="parent",
                    chunk_index=p.chunk_index,
                    section_title=p.section_title,
                    page_number=p.page_number,
                    content=p.content,
                    token_count=p.token_count,
                    char_start=p.char_start,
                    char_end=p.char_end,
                    metadata_json=p.metadata_json,
                )
            )
        vectors = (
            await self._embeddings.embed_documents([c.content for c in children])
            if children
            else []
        )
        for c, vec in zip(children, vectors, strict=True):
            orm_chunks.append(
                DocumentChunk(
                    id=uuid.uuid4(),
                    knowledge_document_id=doc.id,
                    parent_chunk_id=parent_map.get(c.parent_index)
                    if c.parent_index is not None
                    else None,
                    chunk_level="child",
                    chunk_index=c.chunk_index,
                    section_title=c.section_title,
                    page_number=c.page_number,
                    content=c.content,
                    token_count=c.token_count,
                    char_start=c.char_start,
                    char_end=c.char_end,
                    embedding=vec,
                    embedding_model=self._embeddings.model_name,
                    embedding_version=self._embeddings.embedding_version,
                    metadata_json=c.metadata_json,
                )
            )
        await self._repo.replace_knowledge_chunks(knowledge_document_id=doc.id, chunks=orm_chunks)
        return len(children)

    async def archive_knowledge_document(self, *, document_id: UUID, admin_user_id: UUID) -> None:
        doc = await self._repo.get_knowledge_document(document_id)
        if doc is None:
            raise KnowledgeDocumentNotFoundError()
        doc.is_current = False
        doc.status = "archived"
        await self._audit.record(
            user_id=admin_user_id,
            action="knowledge_document.archived",
            entity_type="knowledge_document",
            entity_id=document_id,
        )
        await self._session.commit()
        await self._cache.bump_shared_epoch()

    async def ensure_seed_knowledge_loaded(self) -> int:
        """Idempotently seed built-in India financial knowledge guides if empty."""
        count = await self._repo.count_active_knowledge_documents()
        if count > 0:
            return 0
        seeded = 0
        for item in DEFAULT_INDIA_KNOWLEDGE_CORPUS:
            req = KnowledgeSourceCreateRequest(
                source_name=item["source_name"],
                source_type=item["source_type"],
                authority=item["authority"],
                jurisdiction=item["jurisdiction"],
                base_url=item["base_url"],
                title=item["title"],
                category=item["category"],
                version=item["version"],
                effective_from=item["effective_from"],
                raw_text=item["raw_text"],
            )
            try:
                await self.upsert_and_index_knowledge_document(payload=req)
                seeded += 1
            except KnowledgeSourceConflictError:
                continue
        return seeded

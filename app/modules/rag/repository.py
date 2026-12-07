"""Async SQLAlchemy repository for RAG corpora, private user docs, OCR extractions, and jobs."""

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.rag.models import (
    DocumentChunk,
    DocumentExtraction,
    IngestionJob,
    KnowledgeDocument,
    KnowledgeSource,
    RetrievalAudit,
    UserDocument,
    UserDocumentChunk,
)


class RAGRepository:
    """Strictly parameterized, tenant-isolated persistence layer for M7 RAG & OCR."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Shared Financial Knowledge Base
    # ------------------------------------------------------------------

    async def get_knowledge_source(self, *, name: str, jurisdiction: str) -> KnowledgeSource | None:
        stmt = select(KnowledgeSource).where(
            KnowledgeSource.name == name,
            KnowledgeSource.jurisdiction == jurisdiction,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def create_knowledge_source(self, source: KnowledgeSource) -> KnowledgeSource:
        self.session.add(source)
        await self.session.flush()
        return source

    async def get_knowledge_document(self, document_id: UUID) -> KnowledgeDocument | None:
        stmt = (
            select(KnowledgeDocument)
            .options(selectinload(KnowledgeDocument.source))
            .where(KnowledgeDocument.id == document_id)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_knowledge_document_by_key(
        self, *, source_id: UUID, title: str, version: str
    ) -> KnowledgeDocument | None:
        stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.source_id == source_id,
            KnowledgeDocument.title == title,
            KnowledgeDocument.version == version,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def mark_previous_versions_superseded(
        self,
        *,
        source_id: UUID,
        title: str,
        new_document_id: UUID,
    ) -> None:
        stmt = (
            update(KnowledgeDocument)
            .where(
                KnowledgeDocument.source_id == source_id,
                KnowledgeDocument.title == title,
                KnowledgeDocument.id != new_document_id,
                KnowledgeDocument.is_current.is_(True),
            )
            .values(is_current=False, status="superseded", superseded_by_id=new_document_id)
        )
        await self.session.execute(stmt)

    async def list_sources_with_documents(
        self,
        *,
        jurisdiction: str | None = None,
        category: str | None = None,
        only_current: bool = True,
    ) -> list[KnowledgeSource]:
        stmt = (
            select(KnowledgeSource)
            .options(selectinload(KnowledgeSource.documents))
            .where(KnowledgeSource.is_active.is_(True))
            .order_by(KnowledgeSource.source_type.asc(), KnowledgeSource.name.asc())
        )
        if jurisdiction:
            stmt = stmt.where(KnowledgeSource.jurisdiction == jurisdiction)
        sources = list((await self.session.execute(stmt)).scalars().all())
        if category or only_current:
            for src in sources:
                filtered = [
                    doc
                    for doc in src.documents
                    if (not only_current or (doc.is_current and doc.status == "active"))
                    and (not category or doc.category == category)
                ]
                src.documents = filtered
        return sources

    async def replace_knowledge_chunks(
        self, *, knowledge_document_id: UUID, chunks: list[DocumentChunk]
    ) -> None:
        await self.session.execute(
            delete(DocumentChunk).where(
                DocumentChunk.knowledge_document_id == knowledge_document_id
            )
        )
        for chunk in chunks:
            self.session.add(chunk)
        await self.session.flush()

    async def count_active_knowledge_documents(self) -> int:
        stmt = select(func.count(KnowledgeDocument.id)).where(
            KnowledgeDocument.is_current.is_(True),
            KnowledgeDocument.status == "active",
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    # ------------------------------------------------------------------
    # Private User Document Repository (STRICT user_id scoping)
    # ------------------------------------------------------------------

    async def get_user_storage_usage_bytes(self, user_id: UUID) -> int:
        stmt = select(func.coalesce(func.sum(UserDocument.file_size_bytes), 0)).where(
            UserDocument.user_id == user_id,
            UserDocument.is_deleted.is_(False),
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def get_user_document_by_hash(
        self, *, user_id: UUID, sha256_hash: str
    ) -> UserDocument | None:
        stmt = select(UserDocument).where(
            UserDocument.user_id == user_id,
            UserDocument.sha256_hash == sha256_hash,
            UserDocument.is_deleted.is_(False),
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def create_user_document(self, doc: UserDocument) -> UserDocument:
        self.session.add(doc)
        await self.session.flush()
        return doc

    async def get_user_document(self, *, document_id: UUID, user_id: UUID) -> UserDocument | None:
        stmt = select(UserDocument).where(
            UserDocument.id == document_id,
            UserDocument.user_id == user_id,
            UserDocument.is_deleted.is_(False),
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_user_documents(
        self,
        *,
        user_id: UUID,
        document_type: str | None = None,
        ocr_status: str | None = None,
        indexing_status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[UserDocument], int]:
        base = select(UserDocument).where(
            UserDocument.user_id == user_id,
            UserDocument.is_deleted.is_(False),
        )
        if document_type:
            base = base.where(UserDocument.document_type == document_type)
        if ocr_status:
            base = base.where(UserDocument.ocr_status == ocr_status)
        if indexing_status:
            base = base.where(UserDocument.indexing_status == indexing_status)

        count_stmt = select(func.count()).select_from(base.subquery())
        total = int((await self.session.execute(count_stmt)).scalar_one() or 0)

        items_stmt = (
            base.order_by(UserDocument.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(items_stmt)).scalars().all())
        return items, total

    async def count_user_chunks(self, *, user_id: UUID, document_id: UUID) -> int:
        stmt = select(func.count(UserDocumentChunk.id)).where(
            UserDocumentChunk.user_id == user_id,
            UserDocumentChunk.user_document_id == document_id,
            UserDocumentChunk.chunk_level == "child",
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def replace_user_chunks(
        self, *, user_id: UUID, user_document_id: UUID, chunks: list[UserDocumentChunk]
    ) -> None:
        await self.session.execute(
            delete(UserDocumentChunk).where(
                UserDocumentChunk.user_id == user_id,
                UserDocumentChunk.user_document_id == user_document_id,
            )
        )
        for chunk in chunks:
            self.session.add(chunk)
        await self.session.flush()

    async def delete_user_document_cascade(
        self, *, user_id: UUID, document_id: UUID
    ) -> UserDocument | None:
        doc = await self.get_user_document(document_id=document_id, user_id=user_id)
        if doc is None:
            return None
        await self.session.execute(
            delete(UserDocumentChunk).where(
                UserDocumentChunk.user_id == user_id,
                UserDocumentChunk.user_document_id == document_id,
            )
        )
        await self.session.execute(
            delete(DocumentExtraction).where(
                DocumentExtraction.user_id == user_id,
                DocumentExtraction.user_document_id == document_id,
            )
        )
        doc.is_deleted = True
        doc.deleted_at = datetime.now(UTC)
        doc.extracted_text = None
        doc.sanitized_text = None
        await self.session.flush()
        return doc

    # ------------------------------------------------------------------
    # Document Extraction & Review
    # ------------------------------------------------------------------

    async def create_extraction(self, extraction: DocumentExtraction) -> DocumentExtraction:
        self.session.add(extraction)
        await self.session.flush()
        return extraction

    async def get_latest_extraction(
        self, *, user_id: UUID, document_id: UUID
    ) -> DocumentExtraction | None:
        stmt = (
            select(DocumentExtraction)
            .where(
                DocumentExtraction.user_id == user_id,
                DocumentExtraction.user_document_id == document_id,
            )
            .order_by(
                DocumentExtraction.extraction_version.desc(), DocumentExtraction.created_at.desc()
            )
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    # ------------------------------------------------------------------
    # Ingestion Jobs & Retrieval Audits
    # ------------------------------------------------------------------

    async def create_ingestion_job(self, job: IngestionJob) -> IngestionJob:
        self.session.add(job)
        await self.session.flush()
        return job

    async def get_ingestion_job(
        self, *, job_id: UUID, user_id: UUID | None = None
    ) -> IngestionJob | None:
        stmt = select(IngestionJob).where(IngestionJob.id == job_id)
        if user_id is not None:
            stmt = stmt.where(IngestionJob.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_latest_job_for_document(
        self, *, user_id: UUID, document_id: UUID
    ) -> IngestionJob | None:
        stmt = (
            select(IngestionJob)
            .where(
                IngestionJob.user_id == user_id,
                IngestionJob.user_document_id == document_id,
            )
            .order_by(IngestionJob.created_at.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def create_retrieval_audit(self, audit: RetrievalAudit) -> RetrievalAudit:
        self.session.add(audit)
        await self.session.flush()
        return audit

    async def get_retrieval_audit(self, *, trace_id: UUID, user_id: UUID) -> RetrievalAudit | None:
        stmt = select(RetrievalAudit).where(
            RetrievalAudit.id == trace_id,
            or_(RetrievalAudit.user_id == user_id, RetrievalAudit.user_id.is_(None)),
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    # ------------------------------------------------------------------
    # Parent Chunk Lookup Helpers for Hybrid Search
    # ------------------------------------------------------------------

    async def get_knowledge_parents_by_ids(
        self, parent_ids: list[UUID]
    ) -> dict[UUID, DocumentChunk]:
        if not parent_ids:
            return {}
        stmt = select(DocumentChunk).where(DocumentChunk.id.in_(parent_ids))
        rows = (await self.session.execute(stmt)).scalars().all()
        return {row.id: row for row in rows}

    async def get_user_parents_by_ids(
        self, *, user_id: UUID, parent_ids: list[UUID]
    ) -> dict[UUID, UserDocumentChunk]:
        if not parent_ids:
            return {}
        stmt = select(UserDocumentChunk).where(
            UserDocumentChunk.user_id == user_id,
            UserDocumentChunk.id.in_(parent_ids),
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return {row.id: row for row in rows}

    async def fetch_filtered_knowledge_chunks(
        self,
        *,
        category: str | None = None,
        jurisdiction: str | None = None,
        as_of_date: date | None = None,
        only_current: bool = True,
    ) -> list[tuple[DocumentChunk, KnowledgeDocument, KnowledgeSource]]:
        """Fetch eligible shared chunks with temporal & version bounds (SQLite/PG base)."""
        stmt = (
            select(DocumentChunk, KnowledgeDocument, KnowledgeSource)
            .join(KnowledgeDocument, DocumentChunk.knowledge_document_id == KnowledgeDocument.id)
            .join(KnowledgeSource, KnowledgeDocument.source_id == KnowledgeSource.id)
            .where(
                DocumentChunk.chunk_level == "child",
                KnowledgeSource.is_active.is_(True),
                KnowledgeDocument.status == "active",
            )
        )
        if only_current:
            stmt = stmt.where(KnowledgeDocument.is_current.is_(True))
        if category:
            stmt = stmt.where(KnowledgeDocument.category == category)
        if jurisdiction:
            stmt = stmt.where(KnowledgeDocument.jurisdiction == jurisdiction)
        if as_of_date is not None:
            stmt = stmt.where(
                or_(
                    KnowledgeDocument.effective_from.is_(None),
                    KnowledgeDocument.effective_from <= as_of_date,
                ),
                or_(
                    KnowledgeDocument.effective_until.is_(None),
                    KnowledgeDocument.effective_until >= as_of_date,
                ),
            )
        rows = (await self.session.execute(stmt)).all()
        return [(r[0], r[1], r[2]) for r in rows]

    async def fetch_filtered_user_chunks(
        self,
        *,
        user_id: UUID,
        document_type: str | None = None,
        document_ids: list[UUID] | None = None,
    ) -> list[tuple[UserDocumentChunk, UserDocument]]:
        """Fetch eligible private chunks strictly filtered by `user_id` & non-deleted."""
        stmt = (
            select(UserDocumentChunk, UserDocument)
            .join(UserDocument, UserDocumentChunk.user_document_id == UserDocument.id)
            .where(
                UserDocumentChunk.user_id == user_id,
                UserDocument.user_id == user_id,
                UserDocument.is_deleted.is_(False),
                UserDocumentChunk.chunk_level == "child",
            )
        )
        if document_type:
            stmt = stmt.where(UserDocument.document_type == document_type)
        if document_ids:
            stmt = stmt.where(UserDocument.id.in_(document_ids))
        rows = (await self.session.execute(stmt)).all()
        return [(r[0], r[1]) for r in rows]

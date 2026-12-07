"""Hybrid dense (pgvector) + sparse (PostgreSQL FTS) retriever with RRF & parent expansion."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import func, or_, select, type_coerce
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.rag.embeddings.base import EmbeddingProvider, cosine_similarity
from app.modules.rag.models import (
    DEFAULT_VECTOR_DIM,
    DocumentChunk,
    KnowledgeDocument,
    KnowledgeSource,
    UserDocument,
    UserDocumentChunk,
)
from app.modules.rag.repository import RAGRepository
from app.modules.rag.retrieval.reranker import RetrievalCandidate

_WORD_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True, slots=True)
class HybridRetrievalStats:
    """Telemetry counts returned alongside fused RetrievalCandidates."""

    candidates: list[RetrievalCandidate]
    dense_hits_count: int
    sparse_hits_count: int


def _bm25_like_score(query: str, document_text: str) -> float:
    q_terms = _WORD_RE.findall(query.lower())
    if not q_terms:
        return 0.0
    d_terms = _WORD_RE.findall(document_text.lower())
    if not d_terms:
        return 0.0
    counts = Counter(d_terms)
    doc_len = len(d_terms)
    avg_dl = 65.0
    k1 = 1.5
    b = 0.75
    score = 0.0
    for term in set(q_terms):
        tf = counts.get(term, 0)
        if tf == 0:
            continue
        denom = tf + k1 * (1.0 - b + b * (doc_len / avg_dl))
        score += (tf * (k1 + 1.0)) / max(denom, 1e-6)
    return score


def reciprocal_rank_fusion(
    ranked_lists: list[list[RetrievalCandidate]],
    *,
    rrf_k: int = 60,
) -> list[RetrievalCandidate]:
    """Fuse multiple ranked candidate lists via Reciprocal Rank Fusion (1 / (k + rank))."""
    by_key: dict[tuple[str, UUID], RetrievalCandidate] = {}
    scores: dict[tuple[str, UUID], float] = {}

    for lst in ranked_lists:
        for rank, cand in enumerate(lst, start=1):
            key = (cand.corpus, cand.chunk_id)
            if key not in by_key:
                by_key[key] = cand
            else:
                existing = by_key[key]
                existing.dense_score = max(existing.dense_score, cand.dense_score)
                existing.sparse_score = max(existing.sparse_score, cand.sparse_score)
            scores[key] = scores.get(key, 0.0) + (1.0 / (rrf_k + rank))

    fused = list(by_key.values())
    for cand in fused:
        cand.rrf_score = round(scores[(cand.corpus, cand.chunk_id)], 6)
    fused.sort(key=lambda c: c.rrf_score, reverse=True)
    return fused


class HybridRetriever:
    """Executes dense pgvector + FTS sparse search across isolated shared & private corpora."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        embedding_provider: EmbeddingProvider,
    ) -> None:
        self._session = session
        self._repo = RAGRepository(session)
        self._embeddings = embedding_provider

    def _is_postgresql(self) -> bool:
        bind = self._session.get_bind()
        return bind is not None and bind.dialect.name == "postgresql"

    async def _search_shared_pg(
        self,
        *,
        query_text: str,
        query_vector: list[float],
        top_k_dense: int,
        top_k_sparse: int,
        category: str | None,
        jurisdiction: str | None,
        as_of_date: date | None,
        only_current: bool,
    ) -> tuple[list[RetrievalCandidate], list[RetrievalCandidate]]:
        base_filters = [
            DocumentChunk.chunk_level == "child",
            KnowledgeSource.is_active.is_(True),
            KnowledgeDocument.status == "active",
        ]
        if only_current:
            base_filters.append(KnowledgeDocument.is_current.is_(True))
        if category:
            base_filters.append(KnowledgeDocument.category == category)
        if jurisdiction:
            base_filters.append(KnowledgeDocument.jurisdiction == jurisdiction)
        if as_of_date is not None:
            base_filters.append(
                or_(
                    KnowledgeDocument.effective_from.is_(None),
                    KnowledgeDocument.effective_from <= as_of_date,
                )
            )
            base_filters.append(
                or_(
                    KnowledgeDocument.effective_until.is_(None),
                    KnowledgeDocument.effective_until >= as_of_date,
                )
            )

        vec_col = type_coerce(DocumentChunk.embedding, Vector(DEFAULT_VECTOR_DIM))
        distance_expr = vec_col.cosine_distance(query_vector)
        dense_stmt = (
            select(DocumentChunk, KnowledgeDocument, KnowledgeSource, distance_expr.label("dist"))
            .join(KnowledgeDocument, DocumentChunk.knowledge_document_id == KnowledgeDocument.id)
            .join(KnowledgeSource, KnowledgeDocument.source_id == KnowledgeSource.id)
            .where(*base_filters, DocumentChunk.embedding.is_not(None))
            .order_by(distance_expr.asc())
            .limit(top_k_dense)
        )
        dense_rows = (await self._session.execute(dense_stmt)).all()
        dense_cands = [
            RetrievalCandidate(
                chunk_id=chk.id,
                parent_chunk_id=chk.parent_chunk_id,
                corpus="shared_knowledge",
                document_id=kdoc.id,
                document_title=kdoc.title,
                source_authority=ksrc.authority,
                section_title=chk.section_title,
                page_number=chk.page_number,
                version=kdoc.version,
                effective_from=kdoc.effective_from,
                content=chk.content,
                dense_score=round(max(0.0, 1.0 - float(dist)), 4),
            )
            for chk, kdoc, ksrc, dist in dense_rows
        ]

        if top_k_sparse <= 0:
            return dense_cands, []

        ts_vec = func.to_tsvector("english", DocumentChunk.content)
        ts_query = func.websearch_to_tsquery("english", query_text)
        rank_expr = func.ts_rank_cd(ts_vec, ts_query)
        sparse_stmt = (
            select(DocumentChunk, KnowledgeDocument, KnowledgeSource, rank_expr.label("rank"))
            .join(KnowledgeDocument, DocumentChunk.knowledge_document_id == KnowledgeDocument.id)
            .join(KnowledgeSource, KnowledgeDocument.source_id == KnowledgeSource.id)
            .where(*base_filters, ts_vec.op("@@")(ts_query))
            .order_by(rank_expr.desc())
            .limit(top_k_sparse)
        )
        sparse_rows = (await self._session.execute(sparse_stmt)).all()
        sparse_cands = [
            RetrievalCandidate(
                chunk_id=chk.id,
                parent_chunk_id=chk.parent_chunk_id,
                corpus="shared_knowledge",
                document_id=kdoc.id,
                document_title=kdoc.title,
                source_authority=ksrc.authority,
                section_title=chk.section_title,
                page_number=chk.page_number,
                version=kdoc.version,
                effective_from=kdoc.effective_from,
                content=chk.content,
                sparse_score=round(float(rank), 4),
            )
            for chk, kdoc, ksrc, rank in sparse_rows
        ]
        return dense_cands, sparse_cands

    async def _search_private_pg(
        self,
        *,
        user_id: UUID,
        query_text: str,
        query_vector: list[float],
        top_k_dense: int,
        top_k_sparse: int,
        document_type: str | None,
        document_ids: list[UUID] | None,
    ) -> tuple[list[RetrievalCandidate], list[RetrievalCandidate]]:
        base_filters = [
            UserDocumentChunk.user_id == user_id,
            UserDocument.user_id == user_id,
            UserDocument.is_deleted.is_(False),
            UserDocumentChunk.chunk_level == "child",
        ]
        if document_type:
            base_filters.append(UserDocument.document_type == document_type)
        if document_ids:
            base_filters.append(UserDocument.id.in_(document_ids))

        vec_col = type_coerce(UserDocumentChunk.embedding, Vector(DEFAULT_VECTOR_DIM))
        distance_expr = vec_col.cosine_distance(query_vector)
        dense_stmt = (
            select(UserDocumentChunk, UserDocument, distance_expr.label("dist"))
            .join(UserDocument, UserDocumentChunk.user_document_id == UserDocument.id)
            .where(*base_filters, UserDocumentChunk.embedding.is_not(None))
            .order_by(distance_expr.asc())
            .limit(top_k_dense)
        )
        dense_rows = (await self._session.execute(dense_stmt)).all()
        dense_cands = [
            RetrievalCandidate(
                chunk_id=chk.id,
                parent_chunk_id=chk.parent_chunk_id,
                corpus="private_documents",
                document_id=udoc.id,
                document_title=udoc.original_file_name,
                source_authority="User Uploaded Document",
                section_title=chk.section_title,
                page_number=chk.page_number,
                version=None,
                effective_from=None,
                content=chk.content,
                dense_score=round(max(0.0, 1.0 - float(dist)), 4),
            )
            for chk, udoc, dist in dense_rows
        ]

        if top_k_sparse <= 0:
            return dense_cands, []

        ts_vec = func.to_tsvector("english", UserDocumentChunk.content)
        ts_query = func.websearch_to_tsquery("english", query_text)
        rank_expr = func.ts_rank_cd(ts_vec, ts_query)
        sparse_stmt = (
            select(UserDocumentChunk, UserDocument, rank_expr.label("rank"))
            .join(UserDocument, UserDocumentChunk.user_document_id == UserDocument.id)
            .where(*base_filters, ts_vec.op("@@")(ts_query))
            .order_by(rank_expr.desc())
            .limit(top_k_sparse)
        )
        sparse_rows = (await self._session.execute(sparse_stmt)).all()
        sparse_cands = [
            RetrievalCandidate(
                chunk_id=chk.id,
                parent_chunk_id=chk.parent_chunk_id,
                corpus="private_documents",
                document_id=udoc.id,
                document_title=udoc.original_file_name,
                source_authority="User Uploaded Document",
                section_title=chk.section_title,
                page_number=chk.page_number,
                version=None,
                effective_from=None,
                content=chk.content,
                sparse_score=round(float(rank), 4),
            )
            for chk, udoc, rank in sparse_rows
        ]
        return dense_cands, sparse_cands

    async def _search_shared_fallback(
        self,
        *,
        query_text: str,
        query_vector: list[float],
        top_k_dense: int,
        top_k_sparse: int,
        category: str | None,
        jurisdiction: str | None,
        as_of_date: date | None,
        only_current: bool,
    ) -> tuple[list[RetrievalCandidate], list[RetrievalCandidate]]:
        rows = await self._repo.fetch_filtered_knowledge_chunks(
            category=category,
            jurisdiction=jurisdiction,
            as_of_date=as_of_date,
            only_current=only_current,
        )
        dense_scored: list[RetrievalCandidate] = []
        sparse_scored: list[RetrievalCandidate] = []
        for chk, kdoc, ksrc in rows:
            sim = cosine_similarity(query_vector, chk.embedding or [])
            dense_scored.append(
                RetrievalCandidate(
                    chunk_id=chk.id,
                    parent_chunk_id=chk.parent_chunk_id,
                    corpus="shared_knowledge",
                    document_id=kdoc.id,
                    document_title=kdoc.title,
                    source_authority=ksrc.authority,
                    section_title=chk.section_title,
                    page_number=chk.page_number,
                    version=kdoc.version,
                    effective_from=kdoc.effective_from,
                    content=chk.content,
                    dense_score=round(max(0.0, sim), 4),
                )
            )
            bm25 = _bm25_like_score(
                query_text, f"{kdoc.title} {chk.section_title or ''} {chk.content}"
            )
            if bm25 > 0:
                sparse_scored.append(
                    RetrievalCandidate(
                        chunk_id=chk.id,
                        parent_chunk_id=chk.parent_chunk_id,
                        corpus="shared_knowledge",
                        document_id=kdoc.id,
                        document_title=kdoc.title,
                        source_authority=ksrc.authority,
                        section_title=chk.section_title,
                        page_number=chk.page_number,
                        version=kdoc.version,
                        effective_from=kdoc.effective_from,
                        content=chk.content,
                        sparse_score=round(bm25, 4),
                    )
                )
        dense_scored.sort(key=lambda c: c.dense_score, reverse=True)
        sparse_scored.sort(key=lambda c: c.sparse_score, reverse=True)
        return dense_scored[:top_k_dense], sparse_scored[:top_k_sparse]

    async def _search_private_fallback(
        self,
        *,
        user_id: UUID,
        query_text: str,
        query_vector: list[float],
        top_k_dense: int,
        top_k_sparse: int,
        document_type: str | None,
        document_ids: list[UUID] | None,
    ) -> tuple[list[RetrievalCandidate], list[RetrievalCandidate]]:
        rows = await self._repo.fetch_filtered_user_chunks(
            user_id=user_id,
            document_type=document_type,
            document_ids=document_ids,
        )
        dense_scored: list[RetrievalCandidate] = []
        sparse_scored: list[RetrievalCandidate] = []
        for chk, udoc in rows:
            sim = cosine_similarity(query_vector, chk.embedding or [])
            dense_scored.append(
                RetrievalCandidate(
                    chunk_id=chk.id,
                    parent_chunk_id=chk.parent_chunk_id,
                    corpus="private_documents",
                    document_id=udoc.id,
                    document_title=udoc.original_file_name,
                    source_authority="User Uploaded Document",
                    section_title=chk.section_title,
                    page_number=chk.page_number,
                    version=None,
                    effective_from=None,
                    content=chk.content,
                    dense_score=round(max(0.0, sim), 4),
                )
            )
            bm25 = _bm25_like_score(query_text, f"{udoc.original_file_name} {chk.content}")
            if bm25 > 0:
                sparse_scored.append(
                    RetrievalCandidate(
                        chunk_id=chk.id,
                        parent_chunk_id=chk.parent_chunk_id,
                        corpus="private_documents",
                        document_id=udoc.id,
                        document_title=udoc.original_file_name,
                        source_authority="User Uploaded Document",
                        section_title=chk.section_title,
                        page_number=chk.page_number,
                        version=None,
                        effective_from=None,
                        content=chk.content,
                        sparse_score=round(bm25, 4),
                    )
                )
        dense_scored.sort(key=lambda c: c.dense_score, reverse=True)
        sparse_scored.sort(key=lambda c: c.sparse_score, reverse=True)
        return dense_scored[:top_k_dense], sparse_scored[:top_k_sparse]

    async def _attach_parent_context(
        self, *, user_id: UUID | None, candidates: list[RetrievalCandidate]
    ) -> None:
        shared_pids = list(
            {
                c.parent_chunk_id
                for c in candidates
                if c.corpus == "shared_knowledge" and c.parent_chunk_id is not None
            }
        )
        private_pids = list(
            {
                c.parent_chunk_id
                for c in candidates
                if c.corpus == "private_documents" and c.parent_chunk_id is not None
            }
        )
        shared_parents = await self._repo.get_knowledge_parents_by_ids(shared_pids)
        private_parents = (
            await self._repo.get_user_parents_by_ids(user_id=user_id, parent_ids=private_pids)
            if user_id and private_pids
            else {}
        )
        for cand in candidates:
            if cand.parent_chunk_id is None:
                cand.parent_content = cand.content
            elif cand.corpus == "shared_knowledge":
                parent_s = shared_parents.get(cand.parent_chunk_id)
                cand.parent_content = parent_s.content if parent_s is not None else cand.content
            else:
                parent_p = private_parents.get(cand.parent_chunk_id)
                cand.parent_content = parent_p.content if parent_p is not None else cand.content

    async def retrieve_and_fuse(
        self,
        *,
        queries: list[str],
        scope: str,
        user_id: UUID | None,
        top_k_dense: int = 20,
        top_k_sparse: int = 20,
        category: str | None = None,
        jurisdiction: str | None = None,
        document_type: str | None = None,
        document_ids: list[UUID] | None = None,
        as_of_date: date | None = None,
        only_current: bool = True,
        hyde_vector: list[float] | None = None,
    ) -> HybridRetrievalStats:
        """Run multi-query dense + sparse search, fuse via RRF, and attach parent chunks."""
        use_pg = self._is_postgresql()
        query_vecs = await self._embeddings.embed_documents(queries)
        ranked_lists: list[list[RetrievalCandidate]] = []
        dense_total = 0
        sparse_total = 0

        for q_text, q_vec in zip(queries, query_vecs, strict=True):
            if scope in ("shared_knowledge", "combined"):
                d_s, s_s = await (
                    self._search_shared_pg(
                        query_text=q_text,
                        query_vector=q_vec,
                        top_k_dense=top_k_dense,
                        top_k_sparse=top_k_sparse,
                        category=category,
                        jurisdiction=jurisdiction,
                        as_of_date=as_of_date,
                        only_current=only_current,
                    )
                    if use_pg
                    else self._search_shared_fallback(
                        query_text=q_text,
                        query_vector=q_vec,
                        top_k_dense=top_k_dense,
                        top_k_sparse=top_k_sparse,
                        category=category,
                        jurisdiction=jurisdiction,
                        as_of_date=as_of_date,
                        only_current=only_current,
                    )
                )
                dense_total += len(d_s)
                sparse_total += len(s_s)
                if d_s:
                    ranked_lists.append(d_s)
                if s_s:
                    ranked_lists.append(s_s)

            if scope in ("private_documents", "combined") and user_id is not None:
                d_p, s_p = await (
                    self._search_private_pg(
                        user_id=user_id,
                        query_text=q_text,
                        query_vector=q_vec,
                        top_k_dense=top_k_dense,
                        top_k_sparse=top_k_sparse,
                        document_type=document_type,
                        document_ids=document_ids,
                    )
                    if use_pg
                    else self._search_private_fallback(
                        user_id=user_id,
                        query_text=q_text,
                        query_vector=q_vec,
                        top_k_dense=top_k_dense,
                        top_k_sparse=top_k_sparse,
                        document_type=document_type,
                        document_ids=document_ids,
                    )
                )
                dense_total += len(d_p)
                sparse_total += len(s_p)
                if d_p:
                    ranked_lists.append(d_p)
                if s_p:
                    ranked_lists.append(s_p)

        # Optional non-evidentiary HyDE vector recall augmentation
        if hyde_vector is not None:
            if scope in ("shared_knowledge", "combined"):
                d_h, _ = await (
                    self._search_shared_pg(
                        query_text=queries[0],
                        query_vector=hyde_vector,
                        top_k_dense=math.ceil(top_k_dense / 2),
                        top_k_sparse=0,
                        category=category,
                        jurisdiction=jurisdiction,
                        as_of_date=as_of_date,
                        only_current=only_current,
                    )
                    if use_pg
                    else self._search_shared_fallback(
                        query_text=queries[0],
                        query_vector=hyde_vector,
                        top_k_dense=math.ceil(top_k_dense / 2),
                        top_k_sparse=0,
                        category=category,
                        jurisdiction=jurisdiction,
                        as_of_date=as_of_date,
                        only_current=only_current,
                    )
                )
                if d_h:
                    ranked_lists.append(d_h)
            if scope in ("private_documents", "combined") and user_id is not None:
                d_ph, _ = await (
                    self._search_private_pg(
                        user_id=user_id,
                        query_text=queries[0],
                        query_vector=hyde_vector,
                        top_k_dense=math.ceil(top_k_dense / 2),
                        top_k_sparse=0,
                        document_type=document_type,
                        document_ids=document_ids,
                    )
                    if use_pg
                    else self._search_private_fallback(
                        user_id=user_id,
                        query_text=queries[0],
                        query_vector=hyde_vector,
                        top_k_dense=math.ceil(top_k_dense / 2),
                        top_k_sparse=0,
                        document_type=document_type,
                        document_ids=document_ids,
                    )
                )
                if d_ph:
                    ranked_lists.append(d_ph)

        fused = reciprocal_rank_fusion(ranked_lists)
        await self._attach_parent_context(user_id=user_id, candidates=fused[:30])
        return HybridRetrievalStats(
            candidates=fused,
            dense_hits_count=dense_total,
            sparse_hits_count=sparse_total,
        )

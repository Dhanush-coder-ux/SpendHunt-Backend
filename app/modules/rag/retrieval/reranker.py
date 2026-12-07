"""Pluggable RerankingProvider & Financial Cross-Feature Reranker."""

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from uuid import UUID

_WORD_RE = re.compile(r"[a-z0-9.%]+")


@dataclass(slots=True)
class RetrievalCandidate:
    """Unified chunk candidate shared across dense/sparse fusion, reranking, and expansion."""

    chunk_id: UUID
    parent_chunk_id: UUID | None
    corpus: str  # "shared_knowledge" | "private_documents"
    document_id: UUID
    document_title: str
    source_authority: str
    section_title: str | None
    page_number: int | None
    version: str | None
    effective_from: Any
    content: str
    parent_content: str | None = None
    dense_score: float = 0.0
    sparse_score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: float = 0.0


class RerankingProvider(ABC):
    """Pluggable reranker interface supporting heuristic cross-features or neural models."""

    provider_name: str = "heuristic"

    @abstractmethod
    async def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievalCandidate],
        top_k: int,
    ) -> list[RetrievalCandidate]:
        """Score and sort candidates cleanly descending by relevance."""


class FinancialCrossEncoderReranker(RerankingProvider):
    """Deterministic multi-signal reranker emphasizing entities, section numbers, and RRF."""

    provider_name = "financial_cross_encoder"

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievalCandidate],
        top_k: int,
    ) -> list[RetrievalCandidate]:
        if not candidates:
            return []

        q_tokens = [t for t in _WORD_RE.findall(query.lower()) if len(t) > 1]
        q_set = set(q_tokens)
        q_numbers = {t for t in q_tokens if any(ch.isdigit() for ch in t)}
        max_rrf = max((c.rrf_score for c in candidates), default=1.0) or 1.0

        for cand in candidates:
            text_lower = cand.content.lower()
            title_lower = (cand.document_title or "").lower()
            sec_lower = (cand.section_title or "").lower()
            c_tokens = set(_WORD_RE.findall(text_lower))

            lexical_cov = (len(q_set & c_tokens) / max(len(q_set), 1)) if q_set else 0.0
            exact_num_cov = (
                (len(q_numbers & c_tokens) / max(len(q_numbers), 1)) if q_numbers else 0.0
            )
            title_cov = (
                len(q_set & set(_WORD_RE.findall(f"{title_lower} {sec_lower}")))
                / max(len(q_set), 1)
                if q_set
                else 0.0
            )
            phrase_bonus = (
                0.15 if len(query.strip()) >= 6 and query.strip().lower() in text_lower else 0.0
            )

            norm_rrf = cand.rrf_score / max_rrf
            combined = (
                0.42 * norm_rrf
                + 0.30 * lexical_cov
                + 0.15 * cand.dense_score
                + 0.08 * title_cov
                + 0.05 * exact_num_cov
                + phrase_bonus
            )
            cand.rerank_score = round(min(max(combined, 0.0), 1.0), 4)

        ranked = sorted(candidates, key=lambda c: c.rerank_score, reverse=True)
        return ranked[:top_k]


def get_reranking_provider() -> RerankingProvider:
    """Return configured RerankingProvider instance."""
    return FinancialCrossEncoderReranker()

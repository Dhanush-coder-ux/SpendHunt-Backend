"""Self-RAG evidence grading & bounded corrective retrieval loop."""

import re
from dataclasses import dataclass

from app.modules.rag.retrieval.reranker import RetrievalCandidate

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOP_WORDS = frozenset(
    {
        "what",
        "when",
        "where",
        "which",
        "how",
        "much",
        "many",
        "the",
        "for",
        "and",
        "with",
        "from",
        "under",
        "does",
        "have",
        "about",
        "into",
        "your",
        "that",
        "this",
    }
)


@dataclass(frozen=True, slots=True)
class EvidenceAssessment:
    """Self-RAG relevance & sufficiency assessment over retrieved chunks."""

    confidence: float
    is_sufficient: bool
    reason: str
    broadened_query: str | None


def evaluate_evidence_sufficiency(
    *,
    query: str,
    ranked_candidates: list[RetrievalCandidate],
    min_confidence: float = 0.25,
) -> EvidenceAssessment:
    """Assess whether top retrieved evidence meaningfully addresses query concepts."""
    if not ranked_candidates:
        tokens = [t for t in _WORD_RE.findall(query.lower()) if len(t) > 2 and t not in _STOP_WORDS]
        return EvidenceAssessment(
            confidence=0.0,
            is_sufficient=False,
            reason="No matching chunks retrieved.",
            broadened_query=" ".join(tokens[:4]) if tokens else None,
        )

    top = ranked_candidates[:4]
    max_rerank = max(c.rerank_score for c in top)
    q_terms = {t for t in _WORD_RE.findall(query.lower()) if len(t) > 2 and t not in _STOP_WORDS}
    combined_text = " ".join(f"{c.document_title} {c.content}".lower() for c in top)
    c_terms = set(_WORD_RE.findall(combined_text))
    overlap_ratio = (len(q_terms & c_terms) / max(len(q_terms), 1)) if q_terms else 0.5

    # Combine top reranker confidence, dense similarity, and term coverage
    max_dense = max(c.dense_score for c in top)
    confidence = round(min(1.0, 0.50 * max_rerank + 0.30 * overlap_ratio + 0.20 * max_dense), 4)
    is_sufficient = confidence >= min_confidence and (overlap_ratio > 0.15 or max_dense >= 0.35)

    broadened: str | None = None
    if not is_sufficient:
        missing = [t for t in sorted(q_terms) if t not in c_terms][:3]
        kept = sorted(q_terms)[:4]
        broadened = " ".join(missing or kept)

    return EvidenceAssessment(
        confidence=confidence,
        is_sufficient=is_sufficient,
        reason=(
            "Sufficient grounded evidence found."
            if is_sufficient
            else "Retrieved evidence lacked sufficient lexical or semantic alignment."
        ),
        broadened_query=broadened or None,
    )

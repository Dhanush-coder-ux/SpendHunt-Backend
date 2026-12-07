"""Context compression, parent context expansion, and citation validation."""

import re

from app.modules.rag.retrieval.reranker import RetrievalCandidate
from app.modules.rag.schemas import RAGCitation

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_HAS_NUMBER_RE = re.compile(r"\d")


def compress_chunk_content(*, query: str, text: str, max_chars: int = 420) -> str:
    """Extract highest-signal sentences while preserving monetary numbers, dates, and rules."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned

    sentences = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    if len(sentences) <= 1:
        return cleaned[:max_chars].rstrip() + "..."

    q_tokens = {t for t in _TOKEN_RE.findall(query.lower()) if len(t) > 2}
    scored: list[tuple[int, float, str]] = []
    for idx, sent in enumerate(sentences):
        s = sent.strip()
        if not s:
            continue
        s_tokens = set(_TOKEN_RE.findall(s.lower()))
        overlap = len(q_tokens & s_tokens) / max(len(q_tokens), 1)
        num_bonus = 0.25 if _HAS_NUMBER_RE.search(s) else 0.0
        scored.append((idx, overlap + num_bonus, s))

    top_idxs = {idx for idx, _, _ in sorted(scored, key=lambda x: x[1], reverse=True)[:4]}
    ordered = [s for idx, _, s in scored if idx in top_idxs]
    joined = " ".join(ordered)
    return joined[:max_chars].rstrip() + ("..." if len(joined) > max_chars else "")


def build_validated_citations(
    *,
    candidates: list[RetrievalCandidate],
    query: str,
) -> list[RAGCitation]:
    """Construct verified RAGCitation objects strictly tied to retrieved DB chunk IDs."""
    citations: list[RAGCitation] = []
    seen_chunks: set[str] = set()
    for i, cand in enumerate(candidates, start=1):
        cid_key = str(cand.chunk_id)
        if cid_key in seen_chunks:
            continue
        seen_chunks.add(cid_key)
        excerpt = compress_chunk_content(query=query, text=cand.content, max_chars=240)
        citations.append(
            RAGCitation(
                citation_id=f"[{i}]",
                chunk_id=cand.chunk_id,
                parent_chunk_id=cand.parent_chunk_id,
                corpus="shared_knowledge"
                if cand.corpus == "shared_knowledge"
                else "private_documents",
                document_id=cand.document_id,
                document_title=cand.document_title,
                source_authority=cand.source_authority,
                section_title=cand.section_title,
                page_number=cand.page_number,
                version=cand.version,
                effective_from=cand.effective_from,
                score=cand.rerank_score,
                excerpt=excerpt,
            )
        )
    return citations


def validate_citations(
    *,
    response_text: str,
    retrieved_citations: list[RAGCitation],
) -> list[RAGCitation]:
    """Filter citations so only verified retrieved sources remain."""
    if not retrieved_citations:
        return []
    cited_markers = set(re.findall(r"\[\d+\]", response_text))
    if not cited_markers:
        return retrieved_citations
    matched = [c for c in retrieved_citations if c.citation_id in cited_markers]
    return matched if matched else retrieved_citations

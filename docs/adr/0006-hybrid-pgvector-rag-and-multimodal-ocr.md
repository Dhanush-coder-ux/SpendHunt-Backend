# ADR 0006: Dual-Corpus Hybrid pgvector RAG & Multimodal OCR Pipeline

## Status
Accepted (Milestone 7)

## Decisions

1. **Cross-Dialect `EmbeddingVector` TypeDecorator (`app/modules/rag/models.py`):**
   - Compiles to native `pgvector.sqlalchemy.Vector(768)` on PostgreSQL with HNSW cosine indexes (`m=16, ef_construction=64`) and GIN `to_tsvector('english', content)` indexes in migration `0007_rag_and_multimodal_ocr`, while falling back to `JSON` vector storage for fast in-memory SQLite CI tests.

2. **Strict Separation of Shared Knowledge vs. Private User Documents:**
   - Shared regulatory/tax/financial knowledge (`knowledge_sources`, `knowledge_documents`, `document_chunks`) carries `version`, `is_current`, `effective_from`, and `effective_until`, writable only by `role == "admin"`.
   - Private user files (`user_documents`, `user_document_chunks`, `document_extractions`) mandate non-optional `user_id` predicates across DB queries, opaque storage keys, and cache epochs.

3. **Offline-Capable Multimodal OCR with HITL Accounting Safety:**
   - Local ONNX `RapidOCROCRProvider` + Pillow preprocessing (`EXIF` orient, contrast, sharpen) executes offline, escalating optionally to `GeminiVisionOCRProvider` when configured.
   - Extracted `Decimal` amounts undergo arithmetic reconciliation (`subtotal + tax - discount == total`) and NEVER mutate ledger accounts automatically; transaction posting requires an explicit `AIProposedAction` approval flow via M6 `AIApprovalService`.

4. **Hybrid Dense + FTS + RRF + Rerank + Bounded Self-RAG:**
   - Combines conversational query rewriting, multi-query dense & sparse search, Reciprocal Rank Fusion (`k=60`), Parent-Child expansion, `FinancialCrossEncoderReranker`, contextual compression, and bounded Self-RAG retries (`max_retries <= 2`) returning explicit `insufficient_evidence` flags rather than hallucinating.

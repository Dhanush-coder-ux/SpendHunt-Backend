# Hybrid RAG Integration Validation Report

**Date:** December 7, 2026  
**Scope:** Shared Knowledge Packs + Private Uploaded User Documents (`app/modules/rag/`, `app/modules/ai_agents/agents/knowledge_agent.py`, `document_agent.py`, `lib/features/receipt_scanner/`)

---

## 1. Architecture & Corpus Isolation Validation

1. **Two Strictly Separated Corpora:**
   - **Shared Knowledge Corpus (`KnowledgeSource`, `KnowledgeDocument`, `DocumentChunk`):** Seeded with verified Indian tax, RBI, SEBI, and NPS regulatory guides (`ensure_seed_knowledge_loaded`), versioned (`version`, `effective_from`, `effective_until`), and admin-managed.
   - **Private User Document Corpus (`UserDocument`, `UserDocumentChunk`):** Strictly scoped by `UserDocument.user_id == auth.user.id` at SQL query, retrieval, review, proposal, reprocess, and deletion layers.
2. **Hybrid Search, Reciprocal Rank Fusion & Self-RAG (`app/modules/rag/service.py`):**
   - Combines vector similarity (`pgvector` HNSW in PostgreSQL 16; deterministic projection fallback `finpilot-semantic-proj-v1` offline) with FTS keyword ranking.
   - Supports optional query expansion (`enable_hyde`), query rewriting, reranking, citation compression, and `insufficient_evidence` abstention guard (`evaluate_evidence_sufficiency`).
   - Records every retrieval in `RetrievalAudit` and enforces Redis epoch-based caching (`RAGCacheService.bump_user_epoch(user_id)` on upload, reprocess, and delete).

---

## 2. Audit Checks & Fixes Applied

1. **Markdown Rendering in Knowledge RAG UI (`lib/features/receipt_scanner/screens/knowledge_rag_screen.dart`):**
   - Replaced raw `Text(result.answer)` with `MarkdownMessageView` so RAG answers format headings, bullet points, bold figures, dividers, and tables cleanly alongside `PRIVAT DOC` / `SHARED GUIDE` citation cards and `insufficient_evidence` warnings.
2. **Tenant Isolation & Lifecycle Integrity (`tests/api/test_audit_regressions.py`):**
   - Verified user-scoped document upload, inspection, synchronous reprocess (`?process_sync=true`), and cascade deletion (`404` when accessed across users).
   - Verified `KnowledgeRagScreen` citation badges and `insufficient_evidence` UI warning (`test/m9_integration_test.dart`).
3. **Cache Invalidation on Delete (`app/modules/rag/ingestion_service.py`):**
   - Confirmed `delete_user_document()` removes DB document/chunks/extractions, removes file storage bytes, writes `document.deleted` audit log, commits, and calls `self._cache.bump_user_epoch(user_id)`.

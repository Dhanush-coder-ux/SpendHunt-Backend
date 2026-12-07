# FinPilot AI — Advanced Hybrid RAG & Multimodal OCR Architecture (Milestone 7)

## 1. Dual-Corpus Architecture & Tenant Isolation

FinPilot separates knowledge strictly into two isolated corpora:

| Corpus | ORM Tables | Access Control | Versioning / Temporal Scope |
| :--- | :--- | :--- | :--- |
| **Shared Financial Knowledge Base** | `knowledge_sources`, `knowledge_documents`, `document_chunks` | Global read; **Admin-only (`role == "admin"`)** write/archive | `version`, `is_current`, `effective_from`, `effective_until`, `superseded_by_id` |
| **Private User Document Corpus** | `user_documents`, `user_document_chunks`, `document_extractions` | **Non-optional `user_id == auth.user.id`** DB & storage isolation | SHA-256 deduplication per user, soft-delete + hard chunk/binary purge |

Cross-tenant leakage is structurally prevented across SQL queries, parent-child expansion, object storage keys (`{user_id}/{document_id}{ext}`), Redis epoch keys (`rag:epoch:user:{user_id}`), and Celery ingestion jobs.

## 2. Multimodal OCR & Structured Financial Extraction

1. **Upload Security Gate (`app/modules/rag/validation.py`)**:
   - Enforces extension allowlist (`.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`, `.pdf`, `.docx`, `.txt`, `.csv`), Content-Type consistency, magic byte signatures, DOCX Zip-Bomb/traversal checks (`<=250` entries, `<=50MB` uncompressed), encrypted/corrupt PDF guard, page limit (`MAX_PDF_PAGES=100`), and per-user cumulative storage quota (`USER_DOCUMENT_QUOTA_BYTES`).
   - Computes SHA-256 content hashes to deduplicate repeat uploads cleanly without re-running OCR or embedding pipelines.
2. **Preprocessing & OCR Abstraction (`app/modules/rag/ingestion/ocr/`)**:
   - Pillow preprocessing applies EXIF rotation correction, RGB conversion, bounding resize (`<=2400px`), autocontrast, and sharpening.
   - `CompositeOCRProvider` runs local offline ONNX `RapidOCROCRProvider` first and falls back to `GeminiVisionOCRProvider` only when configured and local confidence is low or blank.
   - All OCR text passes line-by-line through `sanitize_untrusted_text` before persistence or prompt injection into LLMs.
3. **Structured Extraction & Human-in-the-Loop Accounting (`financial_extractor.py`)**:
   - Extracts `merchant_name`, `transaction_date`, `due_date`, `subtotal_amount`, `tax_amount`, `discount_amount`, `total_amount` (`Decimal`), `invoice_number`, `payment_method`, and `line_items` alongside per-field confidences.
   - Reconciles `subtotal + tax - discount == total` and line-item totals; surfaces mismatches in `reconciliation_warnings_json`.
   - **Invariant**: OCR extraction **never** automatically posts ledger transactions. Calling `POST /api/v1/documents/{id}/propose-transaction` creates a pending `AIProposedAction` (`create_transaction`) via Milestone 6's `AIApprovalService`, which posts only after explicit user approval.

## 3. Asynchronous Ingestion & pgvector Indexing

- **Celery Queues**: `document_ingestion`, `ocr_processing`, `embedding_generation`, `knowledge_sync` track progress inside `ingestion_jobs` (`queued -> running -> completed/failed`) with bounded retries (`max_retries=3`).
- **Parent-Child Hierarchical Chunking**: `chunk_document_hierarchical` respects headings and Markdown/CSV tables, creating broad Parent chunks (`~1400` chars) linked to Child chunks (`~420` chars, `80`-char overlap) embedded via `EmbeddingProvider` (`GeminiEmbeddingProvider` / normalized 768-dim `DeterministicSemanticEmbeddingProvider`).
- **PostgreSQL Indexes (`0007_rag_and_multimodal_ocr`)**: Native `pgvector` `VECTOR(768)` columns with HNSW cosine indexes (`m=16, ef_construction=64`) plus PostgreSQL GIN full-text indexes (`to_tsvector('english', content)`).

## 4. Hybrid Retrieval Pipeline (`app/modules/rag/retrieval/`)

```
Query (+ history) ──▶ Query Rewriter (pronoun resolution + acronym expansion + multi-query)
                          │
                          ├── Optional non-evidentiary HyDE vector (NEVER cited)
                          ▼
            HybridRetriever (PG pgvector <=> + PostgreSQL FTS websearch_to_tsquery)
                          │
                          ▼ Reciprocal Rank Fusion (RRF, k=60)
                          ▼ Parent Chunk Expansion + FinancialCrossEncoderReranker
                          ▼ Self-RAG Sufficiency Evaluator (<=2 bounded retries or gap exit)
                          ▼ Contextual Compression (numbers/dates/rules preserved)
                          ▼ Grounded Synthesis + Verified RAGCitation Builder + RetrievalAudit
```

- **LangGraph Integration**: `knowledge_agent` and `document_agent` join FinPilot's `StateGraph` (`app/modules/ai_agents/graph.py`), combining read-only RAG tools (`search_shared_financial_knowledge`, `search_user_documents`) with M6 financial tools cleanly via `AGENT_TOOL_ALLOWLIST`.

# FinPilot AI — Flutter RAG & Document OCR Integration Guide (Milestone 7)

Base prefix: `/api/v1` — All endpoints require `Authorization: Bearer <access_token>`.

## 1. Document Upload -> Review -> HITL Transaction Workflow

1. **Upload Receipt / Bill / Statement**:
   - `POST /api/v1/documents/upload` (`multipart/form-data`: `file`, optional `document_type`, optional `?process_sync=true` for immediate small-receipt extraction or default async background processing).
   - Returns `DocumentUploadResponse` (`document_id`, `job_id`, `ocr_status`, `indexing_status`, `deduplicated`).
2. **Poll Status (or wait for Notification)**:
   - `GET /api/v1/documents/{document_id}/status`
   - Completion emits notification (`event_type: "document_processed"`, `action_route: "/documents/{id}"`).
3. **Inspect Structured Extraction & Reconciliation Warnings**:
   - `GET /api/v1/documents/{document_id}/extraction` (or `/extracted-data`)
   - Render `merchant_name`, `transaction_date`, `subtotal_amount`, `tax_amount`, `total_amount` (as Decimal strings), `line_items_json`, `field_confidences_json`, and `reconciliation_warnings_json`.
4. **Submit User Review / Corrections**:
   - `POST /api/v1/documents/{document_id}/review` with corrected fields and `review_status: "reviewed" | "approved" | "rejected"`.
5. **Create HITL Transaction Proposal (explicit confirmation required)**:
   - `POST /api/v1/documents/{document_id}/propose-transaction` with `account_id`, optional `category_id`, `transaction_type`.
   - Returns `proposed_action_id` (`status: "pending"`).
   - Confirm or reject using M6 endpoints:
     - `POST /api/v1/ai/actions/{proposed_action_id}/approve`
     - `POST /api/v1/ai/actions/{proposed_action_id}/reject`

## 2. Other Document Endpoints

- `GET /api/v1/documents?document_type=receipt&page=1&page_size=20`
- `GET /api/v1/documents/{document_id}` (includes chunk count, latest extraction, latest job)
- `POST /api/v1/documents/{document_id}/ocr` / `/extract` / `/reprocess`
- `DELETE /api/v1/documents/{document_id}` (cascades storage artifact, chunks, and extractions)

## 3. Hybrid RAG Search & Grounded Q&A Endpoints

- `POST /api/v1/rag/search`:
  - Body: `{ "query": "...", "scope": "shared_knowledge" | "private_documents" | "combined", "top_k": 6, "category": null, "as_of_date": "2026-04-01", "enable_hyde": false }`
  - Returns `trace_id`, `rewritten_queries`, `results` (with `parent_context`), `citations`, `confidence`, `insufficient_evidence`, `cache_hit`, `latency_ms`.
- `POST /api/v1/rag/ask`:
  - Returns `answer` with inline `[1]`, `[2]` citations strictly matched against `citations` array (`citation_id`, `document_id`, `document_title`, `source_authority`, `section_title`, `page_number`, `excerpt`).
  - When `insufficient_evidence == true`, show an explicit "Verify missing evidence" card rather than implying certainty.
- `GET /api/v1/rag/sources`: Lists active official/curated knowledge sources (`rbi`, `sebi`, `income_tax`, etc.).
- `GET /api/v1/rag/citations/{trace_id}`: Audit trail of retrieved sources for any answer.
- `GET /api/v1/rag/jobs/{job_id}`: Owner-scoped job tracking.
- Unified Assistant (`POST /api/v1/ai/chat`) automatically routes tax/regulatory/document questions to `knowledge_agent` and `document_agent` while preserving M6 conversation persistence and SSE streaming (`/ai/chat/stream`).

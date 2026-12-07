# Document Upload, Image Upload & Multimodal OCR Integration Report

**Date:** December 7, 2026  
**Scope:** Flutter (`lib/features/receipt_scanner/`, `lib/core/network/api_client.dart`) & FastAPI (`app/modules/rag/validation.py`, `ingestion_service.py`, `ingestion/extractors/document_extractor.py`, `ingestion/extractors/financial_extractor.py`, `ingestion/ocr/rapidocr_provider.py`, `ingestion/ocr/gemini_vision.py`, `router.py`)

---

## 1. End-to-End Pipeline Architecture

1. **Client Pick & Upload (`ReceiptScannerScreen` -> `DocumentsRagNotifier` -> `ApiClient.uploadMultipart`):**
   - **Image Upload:** `ImagePicker` (`camera` / `gallery`) reads raw bytes and posts `multipart/form-data` to `POST /api/v1/documents/upload?process_sync=true` with `document_type` field and upload progress tracking (`LinearProgressIndicator`).
   - **Document Upload:** `FilePicker.pickFile` accepts `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.heic`, `.docx`, `.txt`, `.csv` — aligned 1:1 with backend `SUPPORTED_DOCUMENT_EXTENSIONS` in `validation.py`.
2. **Backend Validation & Security (`validation.py`):**
   - Enforces empty-body rejection, size limits (`MAX_DOCUMENT_UPLOAD_BYTES`), safe filename sanitization, extension allowlist, MIME type checks, magic byte signature verification (JPEG/PNG/WEBP/HEIC/PDF), ZIP-bomb protection on DOCX archives, null-byte/UTF-8 checks on TXT/CSV, and encrypted/empty/oversized PDF rejection via `pypdf`.
   - Computes per-user SHA-256 hash (`user_id` + `sha256_hash`) to deduplicate identical uploads without wasting storage or OCR compute, and enforces `USER_DOCUMENT_QUOTA_BYTES`.
3. **Multimodal OCR & Text Extraction (`document_extractor.py`, `rapidocr_provider.py`, `gemini_vision.py`):**
   - **Images (`.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`):** Preprocessed (`preprocess_image_for_ocr`) and extracted via `CompositeOCRProvider`: runs local `RapidOCROCRProvider` first and escalates to `GeminiVisionOCRProvider` when configured and confidence `< 0.60` (or local fails).
   - **PDFs (`.pdf`):** Extracts native PDF text layer via `pypdf` page-by-page; pages with sparse text (`< 30` chars) fall back to OCR across embedded page images.
   - **DOCX / CSV / TXT:** Preserves structured Markdown headings and Markdown tables natively; neutralizes prompt-injection directives line-by-line via `sanitize_untrusted_text`.
4. **Structured Field Parsing & Human-in-the-Loop Safety (`financial_extractor.py`, `ingestion_service.py`):**
   - Parses merchant, invoice number, date, currency, subtotal, GST/tax, discount, line items, and total amount using `Decimal` arithmetic (`MONEY_QUANTIZE`), raising explicit `reconciliation_warnings` if totals diverge from line-item/tax sums.
   - **Strict HITL Boundary:** Uploaded receipts/invoices **NEVER auto-post** to ledger accounts or transactions. Users inspect/edit extracted fields, call `POST /api/v1/documents/{id}/review`, generate a pending proposal via `POST /api/v1/documents/{id}/propose-transaction`, and explicitly confirm (`POST /api/v1/ai/actions/{id}/approve`) or reject (`.../reject`).

---

## 2. Audit Fixes Applied

1. **HEIC Support Parity (`receipt_scanner_screen.dart`):** Added `'heic'` to `FilePicker.pickFile(allowedExtensions: ...)` to match backend `SUPPORTED_DOCUMENT_EXTENSIONS`.
2. **Synchronous Reprocess (`documents_rag_repository.dart`, `documents_rag_provider.dart`):** `reprocessDocument` now passes `process_sync: true` and refreshes `activeDocument` + `activeExtraction` in Riverpod state so re-OCR immediately updates the review form.
3. **Error Handling & Confirmation Dialogs (`receipt_scanner_screen.dart`):**
   - Added generic `catch` feedback on `_pickAnyDocument()` for file-read failures.
   - Added `ApiException` handling around HITL `Approve & Post` and `Reject` dialog buttons.
   - Added `ConfirmationDialog` before deleting documents + `ApiException` snackbar handling on Reprocess and Delete actions.
4. **MIME Compatibility Check:** Verified `backend/app/modules/rag/validation.py:174` handles `application/octet-stream` from mobile/desktop `MultipartFile.fromBytes` safely alongside strict magic-byte signature validation.

# PDF Native Extraction & Classification Report

## Architecture & Classification Pipeline

Implemented in `app/modules/rag/ingestion/extractors/document_extractor.py`:

- `_extract_native_pdf_page_text(page)` extracts text via `pypdf` using `extraction_mode="layout"` and `_normalize_layout_text` so two-column headers (`Inv No :` / `Date :`), line-item tables, and summary totals preserve column separation (`"  "`).
- `_classify_pdf_page(native_text, image_count)` classifies each PDF page as `"text_based"`, `"scanned"`, or `"mixed"` using meaningful alphanumeric word counts (`len(words) >= 5`), alphanumeric density (`alnum_ratio >= 0.40`), and embedded page image count instead of raw character length alone.
- `text_based` pages bypass OCR completely (`ocr_used = False`), preventing OCR slowdowns and character noise on digital PDFs.
- `scanned` pages extract embedded images and run the active `OCRProvider`; `mixed` pages merge native text with deduplicated OCR lines (`_deduplicate_ocr_against_native`).
- Page and document classifications (`pdf_classification`, `page_classifications`) are persisted into `UserDocument.metadata_json` and `IngestionJob.metrics_json` by `DocumentIngestionService.process_user_document_pipeline`.

## Verification

- Verified `test_native_pdf_skips_ocr_and_extracts_exact_totals` using `_FailIfCalledOCRProvider` to prove OCR is never invoked on text-based PDFs while extracting `Asian Computers`, `GSTN-2526-2219`, `subtotal_amount=63559.32`, `cgst_amount=5720.34`, `sgst_amount=5720.34`, `total_tax_amount=11440.68`, `total_amount=75000.00`, and zero reconciliation warnings.

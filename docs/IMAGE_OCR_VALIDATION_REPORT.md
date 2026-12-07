# Image OCR Validation Report

## Preprocessing & OCR Pipeline Fixes

1. **Smart Small-Image Upscaling (`app/modules/rag/ingestion/ocr/preprocessor.py`):**
   Receipts and mobile screenshots narrower than `_MIN_READABLE_SHORT_EDGE = 960` (such as `520x1070` `food-bill-generator.webp`) are upscaled cleanly up to `2.0x` (capped at `_MAX_IMAGE_EDGE = 2400`) via `Image.Resampling.LANCZOS`, followed by EXIF transposition and gentle contrast/sharpening normalization. This eliminated `,` -> `.` misreads (`1.081.50` -> `1,081.50`) and restored spaces in merchant names and addresses.
2. **Row-Clustered RapidOCR Reconstruction (`app/modules/rag/ingestion/ocr/rapidocr_provider.py`):**
   Replaced per-box newline joining with adaptive bounding-box row clustering (`row_tol = max(10.0, median_h * 0.55)`) sorted left-to-right by `x_left` so label-amount pairs (`SUBTOTAL  R1,030.00`, `CGST (2.5%)  25.75`, `SGST (2.5%)  25.75`, `TOTAL  1,081.50`) and multi-item rows remain aligned on the same logical line.
3. **OCR Currency & Separator Resilience (`app/modules/rag/ingestion/extractors/financial_extractor.py`):**
   Normalized OCR rupee glyph misreads (`R`/`#` adjacent to formatted decimal amounts) and OCR thousand-dot sequences (`1.081.50` -> `1,081.50`) without altering alphanumeric codes or serial numbers.

## Verification

- Validated directly against `D:\food-bill-generator.webp` in `test_webp_ocr_pipeline_on_annapurna_fixture`:
  - Merchant: `ANNAPURNA FOOD COURT`
  - Receipt/Invoice No: `FB-2041`
  - Date: `2026-10-14` (`UPI`)
  - Subtotal: `1030.00`, CGST: `25.75`, SGST: `25.75`, Total Tax: `51.50`, Grand Total: `1081.50`
  - All 5 line items parsed cleanly with zero reconciliation warnings.

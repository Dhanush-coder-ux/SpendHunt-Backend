# Document Extraction Accuracy Report

## Overview

Root-cause fixes across PDF layout extraction, image preprocessing/OCR row reconstruction, and structured `Decimal` financial field parsing resolved invoice total/tax confusion, missing tax splits, date format misses, and false reconciliation warnings.

## Fixture Validation Summary

| Fixture | Classification | Subtotal | Tax Breakdown | Total Tax | Grand Total | Invoice/Receipt # | Warnings |
| :--- | :--- | ---: | :--- | ---: | ---: | :--- | :--- |
| `Accounting Voucher.pdf` (Asian Computers) | `text_based` (`ocr_used=False`) | `63559.32` | `cgst_amount=5720.34`, `sgst_amount=5720.34`, `igst_amount=null` | `11440.68` | `75000.00` | `GSTN-2526-2219` | `[]` |
| `food-bill-generator.webp` (ANNAPURNA FOOD COURT) | `scanned_image` (`ocr_used=True`) | `1030.00` | `cgst_amount=25.75`, `sgst_amount=25.75`, `igst_amount=null` | `51.50` | `1081.50` | `FB-2041` | `[]` |

## Key Root Causes Eliminated

1. **Grand Total vs Tax Summary Table Confusion:**
   `extract_structured_financial_fields` in `app/modules/rag/ingestion/extractors/financial_extractor.py` previously selected `_TOTAL_RE.findall(...)` last match, which selected the HSN/SAC `Total ... 11,440.68` tax summary row instead of `TOTAL 75,000.00`. Tax summary table boundaries (`_TAX_SUMMARY_HEADER_RE`) are now detected separately and candidate totals are scored against `subtotal + total_tax - discount + shipping + round_off` and `Amount Inwords` corroboration.
2. **Missing Tax Component Separation & Fabricated Zeroes:**
   Individual `cgst_amount`, `sgst_amount`, `igst_amount`, and `other_tax_amount` values are extracted without double-counting HSN summary tables and remain `null` when absent rather than fabricating `0.00`.
3. **Date, Invoice Number & Payment Method Coverage:**
   Added `%d-%b-%y` (`19-Mar-26`) support in `_DATE_PATTERNS`, positional multi-column label-over-value pairing in `_extract_stacked_column_value`, and line-item parsing for both table invoice rows and `qty x item` receipt rows.

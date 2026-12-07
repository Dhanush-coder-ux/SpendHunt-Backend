# Final Regression Test Report

## Execution Scope & Observed Results

| Layer / Command | Scope | Observed Result |
| :--- | :--- | :--- |
| `.\.venv\Scripts\python.exe -m ruff check app tests` | Backend application & test suite | **Passed** (`All checks passed!`) |
| `.\.venv\Scripts\python.exe -m ruff format --check app tests` | Backend formatting across all Python files | **Passed** (`322 files already formatted`) |
| `.\.venv\Scripts\python.exe -m mypy app` | Static type checking across backend `app/` | **Passed** (`Success: no issues found in 276 source files`) |
| `.\.venv\Scripts\python.exe -m pytest -q` | Full backend pytest suite (unit, API, security, integration) | **98 passed, 1 skipped** (`integration/test_live_postgres_redis.py` skipped when live Docker PG/Redis integration env flags are inactive; real `Accounting Voucher.pdf` & `food-bill-generator.webp` extraction tests ran and passed) |
| `flutter analyze` | Complete Flutter project analysis (`lib/` and `test/`) | **Passed** (`No issues found!`) |
| `flutter test` | Complete Flutter unit & widget integration suite | **Passed** (`60 passed, 0 failed`) |

## Key New & Updated Regression Coverage

- **Backend (`tests/api/test_document_intelligence_workflows.py`):**
  - Verifies Asian Computers invoice separation (`75000.00` grand total vs `11440.68` HSN tax total, `CGST 5720.34`, `SGST 5720.34`, zero warnings).
  - Verifies `null` semantics for unstated taxes.
  - Verifies `text_based` PDF classification skips OCR (`_FailIfCalledOCRProvider`).
  - Verifies Annapurna Food Court WebP OCR extraction (`FB-2041`, `1081.50`, `51.50` tax, 5 line items, zero warnings).
  - Verifies SpendHunt AI `document_ids` attachment Q&A, cross-tenant rejection, HITL transaction creation, source document deletion independence, transaction edit (`PATCH`), and ledger reversal (`DELETE`).
- **Frontend (`test/m9_integration_test.dart`, `test/audit_regression_test.dart`):**
  - Verifies 3-tab `KnowledgeRagScreen` (`My Documents`, `Upload Documents`, `Processing Status`) without `AI Knowledge Search`.
  - Verifies SpendHunt AI `InputChip` attachment state, `document_ids` submission payload, citation chips, and `Create Transaction from Document` button.

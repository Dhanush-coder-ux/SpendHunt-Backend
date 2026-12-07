# End-to-End Test & Verification Report

**Date:** December 7, 2026  

---

## 1. Test Classification & Environment Matrix

| Verification Suite | Command Executed | Observed Result | Scope & Conditions |
| :--- | :--- | :--- | :--- |
| **Flutter Static Analysis** | `flutter analyze --no-pub --suppress-analytics` | **PASS** (`No issues found!`, `19.3s`) | Full Flutter codebase (`lib/` + `test/`) including 4-tab `KnowledgeRagScreen` & sidebar entry |
| **Flutter Test Suite** | `flutter test --no-pub --suppress-analytics` | **59 passed, 0 failed** (`~15s`) | Provider unit tests, M9 security/refresh tests, AI deduplication & SSE EOF tests, `MarkdownMessageView` widget tests, `FinancialHealthScreen` & `AIForecastScreen` display checks, CRUD edit/delete tests, `AppSidebar` navigation, and 4-tab `KnowledgeRagScreen` (`_TestHttpAdapter` mocked transport) |
| **Backend Lint & Formatting** | `ruff check app tests` / `ruff format --check app tests` | **PASS** (`All checks passed!`, `321 files` clean) | Full FastAPI backend + test suite after final edit |
| **Backend Type Check** | `mypy app` | **PASS** (`Success: no issues found in 276 source files`) | Strict static typing across `finpilot-backend/app/` |
| **Backend OCR, RAG & Audit Regressions** | `pytest tests/api/test_audit_regressions.py tests/api/test_m7_documents_and_rag.py -v` | **5 passed, 0 failed** (`19.03s`) | PDF & PNG upload, RapidOCR, synchronous reprocess, `/documents/{id}/status`, `/documents/{id}/extraction`, private RAG Q&A, tenant isolation, deletion, AI idempotency & CRUD integrity |
| **Backend Full Pytest Suite** | `pytest tests -v` (from `finpilot-backend`) | **93 passed, 1 skipped** (`115.15s`) | Isolated SQLite `aiosqlite` + `FakeRedis` + offline deterministic embeddings + `RapidOCR` + `UnconfiguredLLMProvider` / `_MockLLMProvider`; includes M1–M8 API/unit/security suites and `test_alembic_upgrade_and_downgrade_cycle` |
| **Live PostgreSQL 16 + pgvector + Redis 7 E2E** | `tests/integration/test_live_postgres_redis.py` | **SKIPPED (1 skipped)** | Skipped automatically when live Postgres/Redis integration environment variables are not supplied; live Flutter UI -> Docker Compose network smoke was not re-executed inside this automated verification run |

---

## 2. Newly Added Regression Coverage

### Flutter (`test/audit_regression_test.dart`)
- **AI Duplicate Prevention:** Asserts streaming `ast_...` placeholder is replaced in-place by backend UUID `message_id` (1 user + 1 assistant bubble), concurrent `sendMessage()` calls are rejected while active, SSE fallback `/ai/chat` reuses the exact same `Idempotency-Key`, and `ApiClient.postSseStream()` flushes final `done` events at EOF without trailing blank lines.
- **Markdown Rendering & Friendly Status Display:** Asserts `MarkdownMessageView` and `AIAssistantScreen` render headings, bold emphasis, bulleted/numbered lists, dividers, and tables without leaking raw `###`/`**`/`---` syntax; asserts `FinancialHealthScreen` (`DATA NEEDED`) and `AIForecastScreen` (`BUILDING HISTORY`) never expose literal `insufficient_data`.
- **CRUD Edit & Delete Parity:** Asserts `CreateBudgetScreen`, `CreateGoalScreen`, `AddLoanScreen`, and `AddSubscriptionScreen` invoke `PATCH` endpoints on edit, and `AccountDetailsScreen` includes Edit button, awaits `DELETE /accounts/{id}`, and shows backend 409 error without popping.

### Backend (`finpilot-backend/tests/api/test_audit_regressions.py`)
- **AI Idempotency Without Conversation ID:** Asserts `POST /api/v1/ai/chat` replays return identical `message_id` and preserve exactly 2 DB messages (`user`, `assistant`) even when `conversation_id` is omitted, while health & forecast replies omit raw `'insufficient_data'` strings and keep `### Important Disclaimer`.
- **Full CRUD & Isolation:** Exercises `POST` / `PATCH` / `DELETE` across Accounts, Categories, Budgets, Goals, Loans, Subscriptions (with cancel), and Investments (verifying `GET /investments?status=active` excludes archived items) plus cross-user `404` checks.
- **PDF & PNG OCR + Tenant Isolation:** Exercises valid PDF & PNG uploads, RapidOCR extraction, synchronous reprocess (`?process_sync=true`), and cross-user `404` enforcement.

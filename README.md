# FinPilot AI — Production Backend

Production-grade FastAPI, PostgreSQL, Redis, Celery, and LangChain/LangGraph backend for **FinPilot AI** (designed for the SpendHunt / FinPilot Flutter frontend).

## Architecture Overview

- **Modular Monolith** with Clean Architecture boundaries:
  - `app/api/v1/` — HTTP presentation layer & REST endpoints
  - `app/core/` — Configuration, Argon2id/JWT security, AI provider & Gemini adapter (`app/core/ai/`), structured JSON logging with secret redaction, request tracing middleware, Redis rate limiting, and global error envelopes
  - `app/database/` — SQLAlchemy 2.x async ORM base (`UUID` PKs, UTC audit timestamps, `NUMERIC` money types, `pgvector` vectors), connection pooling, and Alembic migrations (`0001_baseline` -> ... -> `0008_advanced_financial_intelligence`)
  - `app/modules/authentication/` — Registration, login, lockout protection, rotating refresh tokens with reuse/family revocation, email verification, password reset/change, and session lifecycle
  - `app/modules/users/` — Tenant-isolated profile, `INR`-default preferences, and active session management
  - `app/modules/accounts/` — Multi-type financial accounts (`cash`, `savings`, `current`, `credit_card`, `digital_wallet`), opening balance journal postings, archiving/closure, and `BalanceService` ledger reconciliation
  - `app/modules/categories/` — 18 seeded Indian personal finance system categories plus custom user categories
  - `app/modules/transactions/` — Double-entry `LedgerService`, income/expense/reversal workflows, atomic inter-account transfers with sorted `FOR UPDATE` locks, and `IdempotencyRecord` replay protection
  - `app/modules/budgets/` — Period budgets, category allocations, SQL-computed spending & deduplication
  - `app/modules/savings/` — Savings goals, progress/ETA projections, idempotent contributions, and optional real transfers
  - `app/modules/investments/` — Portfolio holdings, weighted-average cost basis, P&L, allocations, valuations, and `MarketDataProvider` interface
  - `app/modules/loans/` — Reducing-balance & flat-rate `Decimal` EMI calculator, amortization schedules, prepayments, and atomic repayments
  - `app/modules/subscriptions/` — Recurring billing schedules, month-end/leap-year recurrence stepping, upcoming renewals, and reminders without silent auto-debits
  - `app/modules/notifications/` — Persistent user notifications deduplicated by `(user_id, dedupe_key)`
  - `app/modules/analytics/` — SQL/Decimal financial overview, net worth & historical ledger series, spending intelligence & anomaly detection, cash flow intelligence, and epoch-cached aggregations
  - `app/modules/financial_health/` — Configurable 5-pillar wellness scoring engine & monthly snapshots
  - `app/modules/forecasting/` — Deterministic SMA/EMA forecasting, goal ETAs & scenario simulation
  - `app/modules/insights/` — Deduplicated rule-based financial insights with supporting metrics
  - `app/modules/reports/` — Async weekly/monthly/quarterly/yearly reports with PDF & CSV exports
  - `app/modules/intelligence/` — Unified AI-ready `FinancialIntelligenceFacade` (LangGraph-independent)
  - `app/modules/audit/` — Persistent redacted financial & security audit logs
  - `app/integrations/` — Transactional email, market data, and pluggable local/S3 report storage providers
  - `app/modules/ai/` & `app/modules/ai_agents/` — Persistent AI conversations, SSE streaming chat, human-in-the-loop action approvals, read-only LangChain tools across financial analytics, RAG & M8 recommendations/simulations, and LangGraph `StateGraph` orchestrating 13 specialized agents with `AsyncPostgresSaver`
  - `app/modules/rag/` — Dual-corpus pgvector + PostgreSQL FTS hybrid RAG (`knowledge_sources`/`knowledge_documents` & tenant-isolated `user_documents`), RRF, parent-child chunking, reranking, Self-RAG, multimodal OCR (`RapidOCR` + Gemini Vision), `Decimal` extraction reconciliation, and HITL transaction proposals
  - `app/modules/recommendations/` — Milestone 8 deterministic intelligence engine (spending, savings capacity, liquid emergency reserves, Debt Avalanche/Snowball, multi-pace goal projections), 10-category prioritized recommendations with deduplication/feedback personalization, 9 what-if scenario simulations, and multi-step action plans
  - `app/workers/` — Celery + Redis background workers, financial monitoring schedules, AI tasks, `document_ingestion`/`ocr_processing`/`embedding_generation`/`knowledge_sync` queues, and scheduled recommendation & weekly digest sweeps

## Quick Start (Local Development)

```bash
cp .env.example .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

ruff check .
ruff format --check .
mypy app tests
pytest -v
```

### Run With Docker Compose

```bash
docker compose up --build
```

### Key Endpoints (Milestones 1–8)

- **Health:** `GET /health/live`, `GET /health/ready`
- **Authentication:** `/api/v1/auth/{register,login,refresh,logout,logout-all,verify-email,resend-verification,forgot-password,reset-password,change-password,me}`
- **Users:** `/api/v1/users/{profile,preferences,sessions,sessions/{session_id}}`
- **Accounts:** `/api/v1/accounts`, `/api/v1/accounts/{account_id}`, `/api/v1/accounts/{account_id}/{balance,transactions}`
- **Categories:** `/api/v1/categories`, `/api/v1/categories/{category_id}`
- **Transactions & Transfers:** `/api/v1/transactions`, `/api/v1/transactions/{transfer,summary,categories,statistics}`, `/api/v1/transactions/{transaction_id}`
- **Budgets:** `/api/v1/budgets`, `/api/v1/budgets/overview`, `/api/v1/budgets/{budget_id}/{analytics,transactions,categories}`
- **Savings:** `/api/v1/savings/overview`, `/api/v1/savings/goals`, `/api/v1/savings/goals/{goal_id}/{contributions,progress}`
- **Investments:** `/api/v1/investments`, `/api/v1/investments/{portfolio,allocation,performance}`, `/api/v1/investments/{investment_id}/{transactions,valuations}`
- **Loans & EMI:** `/api/v1/loans`, `/api/v1/loans/{overview,calculate-emi}`, `/api/v1/loans/{loan_id}/{schedule,payments}`
- **Subscriptions & Notifications:** `/api/v1/subscriptions/{overview,upcoming}`, `/api/v1/subscriptions/{id}/{pause,resume,cancel}`, `/api/v1/notifications`, `/api/v1/notifications/{read-all,{id}/read}`
- **Analytics & Intelligence:** `/api/v1/analytics/{overview,income,expenses,cashflow,cashflow/history,cashflow/upcoming,net-worth,net-worth/history,net-worth/breakdown,spending,spending/trends,spending/categories,spending/merchants,spending/anomalies,financial-health,financial-health/history,forecast,forecast/expenses,forecast/savings,forecast/scenario,category-breakdown,account-breakdown,budget-performance,savings-progress,investment-performance,loan-liabilities,recurring-expenses,financial-obligations}`
- **Insights & Reports:** `/api/v1/insights`, `/api/v1/insights/{insight_id}`, `/api/v1/insights/{insight_id}/read`, `/api/v1/reports`, `/api/v1/reports/{report_id}`, `/api/v1/reports/{report_id}/download`
- **AI Intelligence:** `/api/v1/ai/{chat,chat/stream}`, `/api/v1/ai/conversations/{,{id},{id}/messages}`, `/api/v1/ai/actions/{action_id}/{approve,reject}`
- **Documents & OCR:** `/api/v1/documents/{upload,,{id},{id}/status,{id}/extraction,{id}/extracted-data,{id}/ocr,{id}/extract,{id}/reprocess,{id}/review,{id}/propose-transaction}`
- **Hybrid RAG & Knowledge:** `/api/v1/rag/{search,ask,sources,sources/{id},citations/{trace_id},jobs/{job_id}}`
- **Recommendations & Intelligence:** `/api/v1/recommendations/{overview,active,history,generate,preferences,{id},{id}/feedback,{id}/accept,{id}/dismiss}`
- **What-If Simulations & Action Plans:** `/api/v1/financial-simulations/{,{id}}`, `/api/v1/action-plans/{,{id},{id}/items,{id}/items/{item_id}}`

## Documentation

- [ADR 0001: Modular Monolith & Financial Data Integrity](docs/adr/0001-modular-monolith-and-database-integrity.md)
- [ADR 0002: Double-Entry Ledger, Projections & Concurrency Control](docs/adr/0002-double-entry-ledger-and-financial-consistency.md)
- [ADR 0003: Financial Management Accounting, Amortization & Recurrence Rules](docs/adr/0003-financial-management-accounting-and-recurrence.md)
- [ADR 0004: Financial Intelligence, Health Scoring, Forecasting & Export Architecture](docs/adr/0004-financial-intelligence-scoring-and-forecasting.md)
- [ADR 0005: LangGraph Multi-Agent Orchestration, Gemini Integration & HITL Safety](docs/adr/0005-langgraph-ai-layer-and-approval-safety.md)
- [ADR 0006: Dual-Corpus Hybrid pgvector RAG & Multimodal OCR Pipeline](docs/adr/0006-hybrid-pgvector-rag-and-multimodal-ocr.md)
- [ADR 0007: Deterministic Financial Intelligence, Recommendations & What-If Simulations](docs/adr/0007-advanced-financial-intelligence.md)
- [M8 Architecture Guide](docs/M8_FINANCIAL_INTELLIGENCE_ARCHITECTURE.md)
- [Flutter Integration Guide: M8 Recommendations, Simulations & Action Plans](docs/FLUTTER_M8_INTEGRATION.md)
- [AI Architecture Guide](docs/AI_ARCHITECTURE.md)
- [RAG & Multimodal OCR Architecture Guide](docs/RAG_ARCHITECTURE.md)
- [Flutter Integration Guide: AI Assistant](docs/FLUTTER_AI_INTEGRATION.md)
- [Flutter Integration Guide: RAG & Document OCR](docs/FLUTTER_RAG_OCR_INTEGRATION.md)
- [API Reference: Auth & Users (v1)](docs/API_AUTH_AND_USERS.md)
- [Flutter Integration Guide: Auth & Users](docs/FLUTTER_AUTH_INTEGRATION.md)
- [Flutter Integration Guide: Financial Core Engine](docs/FLUTTER_FINANCIAL_CORE_INTEGRATION.md)
- [Flutter Integration Guide: Financial Management](docs/FLUTTER_FINANCIAL_MANAGEMENT_INTEGRATION.md)
- [Flutter Integration Guide: Financial Intelligence & Analytics](docs/FLUTTER_FINANCIAL_INTELLIGENCE_INTEGRATION.md)
- [Implementation Progress](docs/IMPLEMENTATION_PROGRESS.md)
#   S p e n d H u n t - B a c k e n d  
 
# ADR 0001: Modular Monolith Architecture & Financial Data Integrity

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

FinPilot AI is a personal finance and AI-powered money management platform designed to integrate with the existing SpendHunt / FinPilot Flutter frontend. The platform handles sensitive financial records (accounts, ledger entries, budgets, loans, investments) alongside an AI multi-agent system powered by LangChain and LangGraph.

## Decisions

1. **Modular Monolith over Microservices:**
   - All business domains (`authentication`, `accounts`, `transactions`, `budgets`, `savings`, `investments`, `loans`, `subscriptions`, `analytics`, `reports`, `ai`) reside in isolated domain packages within a single FastAPI codebase (`app/modules/*` and `app/ai/*`).
   - Avoids premature distributed systems overhead while preserving clear module interfaces for future extraction if required.

2. **Strict Layer Separation & No Direct AI SQL Access:**
   - Routers (`app/api/v1/endpoints/*`) delegate strictly to application services.
   - AI agents (`app/ai/*`) invoke explicit, user-scoped LangChain tools that call validated application services rather than touching SQLAlchemy sessions or generating raw SQL.

3. **Exact Monetary Precision:**
   - All monetary amounts use Python `Decimal` and PostgreSQL `NUMERIC(18, 2)` (rates use `NUMERIC(10, 6)`), never floating-point types.
   - `INR` (ISO 4217) is configured as the default currency.

4. **Security & Observability Baseline:**
   - Passwords are hashed using Argon2id; tokens use short-lived signed JWT access tokens + SHA-256 hashed rotating refresh tokens.
   - Every HTTP request carries `X-Request-ID` / `X-Correlation-ID` headers, OpenTelemetry spans, and structured JSON logs with automatic redaction of credentials and Bearer tokens.

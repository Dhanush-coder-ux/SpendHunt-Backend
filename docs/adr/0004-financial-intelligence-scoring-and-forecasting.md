# ADR 0004: Financial Intelligence, Health Scoring, Forecasting & Export Architecture

## Status
Accepted (Milestone 5)

## Context
Milestone 5 introduces Net Worth intelligence, Spending & Cash Flow intelligence, Financial Health scoring, Deterministic Forecasting, Rule-based Financial Insights, Async PDF/CSV Reporting, Redis analytics caching, and an AI-ready tool facade for future LangGraph orchestration.

## Decisions

1. **Strict Balance Sheet Accounting without Double-Counting:**
   - **Assets** = Cash/Bank/Wallet `FinancialAccount` balances + active `Investment.current_value`. `SavingsGoal.current_amount` is intentionally excluded because goal reserves reside inside bank accounts.
   - **Liabilities** = Credit card negative ledger balances (`max(0, -balance)`) + active `Loan.outstanding_principal`.
   - Historical Net Worth reconstructs cash/credit card balances strictly from `JournalEntryLine` (`posted_at <= as_of`), investments from recorded `InvestmentValuation` snapshots (`valuation_date <= as_of`), and loans from principal minus recorded `LoanPayment.principal_paid`. Missing historical valuations are surfaced explicitly (`missing_valuation_count`, `data_status="partial_missing_valuations"`) and never fabricated.

2. **Transparent Financial Health Scoring (`0..100`):**
   - Evaluates 5 configurable weighted pillars: Savings Rate (25), Emergency Fund Coverage (25), Debt-to-Income Ratio (20), Budget Discipline (15), and Spending Consistency (15).
   - Sparse histories (`< 2` posted transactions or zero trailing income/expenses) return `status = "insufficient_data"` with `overall_score = null`.
   - Always includes a clear non-credit-score, non-advisory disclaimer.

3. **Deterministic Forecasting Without LLM Arithmetic:**
   - Forecasts use `Decimal` Simple Moving Average (SMA) and Exponential Smoothing blended with scheduled recurring EMI + subscription obligations, accompanied by historical `stddev` confidence bands, explicit `actual` vs `estimated` vs `forecasted` tags, assumptions, and non-guarantee disclaimers.

4. **Deduplicated Insights & Async PDF/CSV Reporting:**
   - Insights enforce `UNIQUE(user_id, dedupe_key)` inside savepoint-protected inserts so repeated evaluations never duplicate alerts.
   - Reports aggregate live data asynchronously, write UTF-8 CSV or pure-Python PDF 1.4 files into user-scoped paths verified via `is_relative_to`, and validate strict `user_id` ownership on every metadata read and artifact download.

5. **Safe Cache Invalidation & AI-Ready Facade:**
   - `AnalyticsCache` uses an atomic per-user epoch (`finpilot:analytics:epoch:{user_id}`) incremented on financial mutations, failing open if Redis is offline.
   - `FinancialIntelligenceFacade` exposes all 8 deterministic analytics/intelligence functions without any LangGraph runtime dependency.

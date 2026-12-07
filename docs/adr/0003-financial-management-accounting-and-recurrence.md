# ADR 0003: Financial Management Accounting, Amortization & Recurrence Rules

## Status
Accepted (Milestone 4)

## Context
Milestone 4 introduces Budgets, Savings Goals, Investment Portfolios, Loans & EMI, Subscriptions, Notifications, and Celery monitoring tasks. Each domain touches money or dates with strict invariants and must integrate cleanly with Milestone 3's double-entry ledger without double-counting cash flows.

## Decisions

1. **Dynamic SQL Spending Aggregation & Budget Deduplication:**
   - Budgets never store mutable `spent_amount` columns that drift from transaction edits or reversals.
   - Utilization is computed directly from `transactions` where `status = 'posted'`, `transaction_type = 'expense'`, currency matches, and `transaction_date` falls within `[start_date, end_date]`.
   - Across overlapping budgets, `/budgets/overview` and `/analytics/budget-performance` compute `deduplicated_total_spent` with SQL `OR` predicates over eligible budgets so a transaction matching two budgets is counted once.

2. **Savings Commitments vs. Real Ledger Transfers:**
   - Default goal deposits/withdrawals track goal allocation progress without altering cash account balances.
   - When `execute_account_transfer=true`, `SavingsService` locks the goal (`FOR UPDATE`) and invokes `TransferService.execute_transfer(..., auto_commit=False)` inside the same atomic SQLAlchemy transaction.

3. **Investment Cost-Basis & Fail-Closed Market Pricing:**
   - Holdings track weighted-average purchase price across `buy`/`sip` events and record `realized_pnl` on `sell`/`dividend` while remaining strictly isolated from cash bank ledgers.
   - `MarketDataProvider` defaults to `UnconfiguredMarketDataProvider`, failing closed (`502` on on-demand refresh, no-op in Celery sync) instead of fabricating quotes.

4. **Decimal Reducing-Balance Amortization & Prepayment Allocation:**
   - All EMI and schedule math uses `Decimal` (`ROUND_HALF_UP`). The final installment reconciles remaining principal to exact `0.00` so `SUM(principal_component) == principal_amount`.
   - Loan repayments lock the `Loan` row (`FOR UPDATE`), allocate unpaid interest before principal, support partial and prepayment reductions, close the loan automatically at `0.00`, and optionally post a real `expense` ledger transaction (`auto_commit=False`) when `account_id` is supplied.

5. **No Silent Auto-Debits & Idempotent Notifications:**
   - Subscription cycles clamp calendar month-ends and leap days safely (`Jan 31 -> Feb 28/29 -> Mar 31`).
   - Background Celery tasks generate reminder occurrences (`RecurringPayment`) and persistent `Notification` rows deduplicated via `UNIQUE(user_id, dedupe_key)`, without creating cash `Transaction` rows automatically.

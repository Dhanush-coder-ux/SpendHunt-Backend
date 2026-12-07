# ADR 0002: Double-Entry Ledger, Account Projections & Concurrency Control

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Personal finance applications often store simple mutable account balances that drift under concurrent transfers, partial rollbacks, or transaction edits/deletions. FinPilot AI requires verifiable accounting integrity across asset accounts (`cash`, `savings`, `current`, `digital_wallet`) and liability accounts (`credit_card`).

## Decisions

1. **Double-Entry Bookkeeping Model:**
   - Every monetary state change posts an immutable `JournalEntry` (`status = 'posted'`) with two or more single-sided `JournalEntryLine`s satisfying `SUM(debit_amount) == SUM(credit_amount)`.
   - Posted journal entries and lines are never modified or deleted. Corrections (`DELETE /transactions/{id}` or `PATCH /transactions/{id}` with an amount change) create an offsetting `reversal` `JournalEntry` (`reverses_entry_id`) before posting any adjusted entry.

2. **Signed Asset & Liability Convention:**
   - Asset ledger accounts (`cash`, `savings`, `current`, `digital_wallet`) hold debit-normal positive balances (`SUM(debit) - SUM(credit) >= 0`).
   - Credit card accounts (`credit_card`) map to `liability` ledger accounts with credit-normal balances: spending credits the card (`SUM(debit) - SUM(credit) <= 0`), and transfers/repayments debit the card to reduce liability.
   - `FinancialOverview` aggregates asset accounts into `total_cash_and_bank_balance`, aggregates positive owed credit card debt into `credit_card_liabilities`, and reports `net_available_balance = total_cash_and_bank_balance - credit_card_liabilities`.

3. **Transactional Balance Projections with Ledger Reconciliation:**
   - `FinancialAccount.current_balance` serves as a fast transactional projection updated atomically inside the same database transaction as the `JournalEntry`.
   - `BalanceService.get_reconciled_balance` computes authoritative ledger balance via SQL `SUM(debit_amount) - SUM(credit_amount)` and exposes `is_reconciled` and `discrepancy`.

4. **Deadlock-Free Concurrency & Idempotency:**
   - All multi-account mutations lock `FinancialAccount` rows via `SELECT ... FOR UPDATE` ordered deterministically by ascending UUID (`AccountRepository.get_many_for_update`), eliminating bidirectional transfer deadlocks.
   - `IdempotencyRecord` enforces `(user_id, operation, idempotency_key)` uniqueness with SHA-256 request payload fingerprinting (`409 idempotency_conflict` on payload mismatch, `200 OK` replay on identical retry).

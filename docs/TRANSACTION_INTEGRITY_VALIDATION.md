# Transaction Integrity Validation

## Ledger Consistency & Document Deletion Independence

1. **Double-Entry Posting, Edit, and Reversal (`app/modules/transactions/service.py`):**
   - Creating a transaction via `POST /transactions` or `AIApprovalService.approve_action` posts balanced `JournalEntry` + `JournalEntryLine` rows and updates account `current_balance`.
   - Updating amount via `PATCH /transactions/{id}` creates an immutable reversal journal entry (`create_reversal_entry`) for the prior entry, reverts the old balance delta, and posts a new entry for the updated amount.
   - Deleting/reversing via `DELETE /transactions/{id}` sets `status = "reversed"` and creates an offsetting reversal journal entry while invalidating cached analytics (`invalidate_analytics_for_user`).
2. **Source Document Deletion Preserves Posted Transactions:**
   - Verified in `test_end_to_end_pdf_spendhunt_chat_and_transaction_ledger_preservation`: approving `75000.00` from `Accounting Voucher.pdf` deducted `75000.00` from `100000.00` -> `25000.00`. Subsequent `DELETE /api/v1/documents/{doc_id}` removed document chunks/extraction records while the posted transaction (`75000.00`, `reference_number="GSTN-2526-2219"`, durable audit notes), subsequent edit to `74000.00` (`balance=26000.00`), and reversal back to `100000.00` all remained intact.
3. **Flutter Client Consistency (`lib/core/providers/finance_provider.dart`):**
   - Fallback monthly income, expense, and category spend computations exclude records with `tx.status == 'reversed'`, and transaction/action mutations call `refreshAll()` and analytics refresh immediately.

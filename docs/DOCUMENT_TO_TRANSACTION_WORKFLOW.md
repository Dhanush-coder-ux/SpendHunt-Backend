# Document-to-Transaction Workflow

## End-to-End Human-in-the-Loop Flow

Financial documents never automatically post ledger entries during upload or AI chat. Users explicitly review, customize, and confirm every transaction:

1. **Extraction & Review:** Upload or capture via `Documents & Knowledge` (`/rag`), SpendHunt AI composer (`/ai`), or quick `Scan Receipt` (`/receipt-scanner`). `DocumentExtractionModel` hydrates `merchantName`, `transactionDate`, `subtotalAmount`, `cgstAmount`, `sgstAmount`, `igstAmount`, `totalTaxAmount`, `totalAmount`, `paymentMethod`, `invoiceNumber`, and `lineItems`.
2. **Editable Creation Sheet (`lib/features/receipt_scanner/widgets/document_transaction_dialog.dart`):**
   - Triggered from `KnowledgeRagScreen` (`Create Transaction`) or from `AIAssistantScreen` (`Create Transaction from Document` draft button).
   - Pre-fills merchant, description, invoice/receipt reference number, tax/line-item audit notes, grand total (`totalAmount`), and suggested category matched against the user's categories.
3. **HITL Proposal (`POST /api/v1/documents/{document_id}/propose-transaction`):**
   `DocumentIngestionService.propose_transaction_from_extraction` validates overrides (`merchant_override`, `transaction_date_override`, `reference_number_override`, `currency_override`, `amount_override`, `description_override`) and persists an `AIProposedAction` (`status='pending'`) without altering balances.
4. **Explicit Confirmation (`POST /api/v1/ai/actions/{action_id}/approve`):**
   Tapping **Approve & Post** executes `TransactionService.create_transaction` through `AIApprovalService`, updating double-entry journal lines, account balance projections, analytics caches, and UI providers (`FinanceNotifier.refreshAll()` + `AnalyticsNotifier.refreshDashboardAndReports()`).

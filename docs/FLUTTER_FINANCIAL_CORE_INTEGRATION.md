# Flutter Integration Guide — Financial Core Engine (v1)

This guide defines the backend REST contracts for **Accounts**, **Categories**, **Transactions**, **Transfers**, and **Analytics Summaries**, mapped to the existing Flutter models in `lib/core/models/`:
- `account.dart` (`Account`, `AccountType`)
- `transaction.dart` (`TransactionModel`, `TransactionType`)
- `category_item.dart` (`CategoryItem`)

---

## 1. Enum & Model Field Mapping

### `AccountType` (`lib/core/models/account.dart`)

| Flutter `AccountType` | Backend `account_type` | Accounting Treatment |
| :--- | :--- | :--- |
| `AccountType.savings` | `"savings"` | Asset (positive normal balance) |
| `AccountType.current` | `"current"` | Asset (positive normal balance) |
| `AccountType.cash` | `"cash"` | Asset (positive normal balance) |
| `AccountType.digitalWallet` | `"digital_wallet"` | Asset (positive normal balance) |
| `AccountType.creditCard` | `"credit_card"` | Liability (`current_balance <= 0` when owed; `outstanding_liability >= 0`) |

**Flutter `Account` Compatibility Notes:**
- Flutter `Account.lastFourDigits` maps to `account_number_last_four`.
- Flutter `Account.balance` (`double`) maps to `current_balance` (returned as a quantized decimal string, e.g. `"142850.00"` or `"-18400.00"` for credit cards — parse safely in Dart via `double.parse(json['current_balance'])` or `Decimal.parse` to avoid JSON float drift).
- Backend also returns `outstanding_liability`, `is_liability`, and `status` (`"active"`, `"archived"`, `"closed"`).

### `TransactionType` (`lib/core/models/transaction.dart`)

| Flutter `TransactionType` | Backend `transaction_type` |
| :--- | :--- |
| `TransactionType.income` | `"income"` |
| `TransactionType.expense` | `"expense"` |
| `TransactionType.transfer` | `"transfer"` |

**Flutter `TransactionModel` Mapping Notes:**
- `title` -> `description`
- `amount` -> `amount` (decimal string, always positive `> 0.00`)
- `date` -> `transaction_date` (ISO-8601 UTC timestamp)
- `accountId` / `accountName` -> `account_id` / `account_name`
- `destinationAccountId` / `destinationAccountName` -> `destination_account_id` / `destination_account_name`
- `categoryId` / `categoryName` -> `category_id` / `category_name`
- `notes`, `merchant` -> `notes`, `merchant`
- Backend additionally provides `status` (`"posted"` or `"reversed"`), `transfer_id`, `journal_entry_id`, and `reference_number`.
- **Note on `paymentMethod` & `receiptPath`:** `payment_method` is not stored separately in Milestone 3 (`account_type` identifies the payment rail); receipt attachments (`receiptPath`) will be introduced in Milestone 9 with the Receipt & OCR pipeline.

### `CategoryItem` (`lib/core/models/category_item.dart`)

- Backend `category_type` (`"income"` | `"expense"`) maps to Flutter `TransactionType.income` | `TransactionType.expense`.
- Backend `icon` (Lucide icon name string, e.g. `"utensils"`) and `color` (hex string, e.g. `"#80775C"`) can be mapped via lookup helpers in Flutter (`IconData` / `Color`).
- `is_system` maps to `isDefault`. System categories cannot be edited or deleted.

---

## 2. Idempotency & Concurrency Protection

All financial creation endpoints support the optional HTTP header:
```http
Idempotency-Key: <client-generated-uuid-v4>
```
- Strongly recommended on `POST /api/v1/accounts`, `POST /api/v1/transactions`, and `POST /api/v1/transactions/transfer`.
- Retrying a request after a network timeout with the same `Idempotency-Key` and identical JSON body returns `200 OK` with the previously committed result without duplicating transactions or transfers.
- Reusing an `Idempotency-Key` with a different JSON payload returns `409 Conflict` (`error.code = "idempotency_conflict"`).

---

## 3. Endpoint Contracts & Examples

### Accounts (`/api/v1/accounts`)

- **Create Account (`POST /api/v1/accounts`)**
  ```json
  {
    "name": "HDFC Salary Account",
    "account_type": "savings",
    "currency": "INR",
    "opening_balance": "142850.00",
    "account_number_last_four": "4821",
    "institution": "HDFC Bank",
    "description": "Primary salary account"
  }
  ```
- **Reconciled Balance (`GET /api/v1/accounts/{account_id}/balance`)**
  ```json
  {
    "success": true,
    "data": {
      "account_id": "uuid",
      "account_type": "credit_card",
      "currency": "INR",
      "current_balance": "-18400.00",
      "outstanding_liability": "18400.00",
      "ledger_balance": "-18400.00",
      "is_reconciled": true,
      "discrepancy": "0.00",
      "as_of": "2026-12-05T14:20:00Z"
    }
  }
  ```
- **Archive vs Delete:** Accounts with financial history (`opening_balance > 0`, non-zero balance, or posted transactions/transfers) return `409 account_has_financial_history` on `DELETE`. Use `PATCH /api/v1/accounts/{id}` with `{"status": "archived"}` instead.

### Transactions (`/api/v1/transactions`)

- **Create Income/Expense (`POST /api/v1/transactions`)**
  ```json
  {
    "account_id": "uuid",
    "transaction_type": "expense",
    "amount": "450.00",
    "description": "Lunch at Spice Garden",
    "merchant": "Spice Garden",
    "category_id": "uuid",
    "transaction_date": "2026-12-05T13:15:00Z",
    "notes": "Team lunch"
  }
  ```
- **List & Filter (`GET /api/v1/transactions`)**
  - Query params: `transaction_type`, `account_id`, `category_id`, `status`, `start_date`, `end_date`, `min_amount`, `max_amount`, `search`, `sort_by` (`transaction_date` | `amount` | `created_at`), `sort_order` (`asc` | `desc`), `page`, `page_size` (max `100`).
  - Response uses `PaginatedResponse` with `data: [...]` and `meta: { "page", "page_size", "total_items", "total_pages" }`.
- **Reverse Transaction (`DELETE /api/v1/transactions/{transaction_id}`)**
  - Does not destroy history: marks `status = "reversed"` and posts an offsetting double-entry reversal journal entry.

### Atomic Transfer Flow (`POST /api/v1/transactions/transfer`)

```json
{
  "source_account_id": "uuid-savings",
  "destination_account_id": "uuid-credit-card",
  "amount": "5000.00",
  "description": "Credit card bill payment"
}
```
Returns `201 Created` (or `200 OK` on idempotent replay) with `transfer_id`, `transaction_id`, `journal_entry_id`, `amount`, `currency`, and `status: "completed"`.

### Analytics Summaries (`/api/v1/analytics/*`)

- `GET /api/v1/analytics/overview?period=monthly&currency=INR`
- `GET /api/v1/analytics/income?period=monthly`
- `GET /api/v1/analytics/expenses?period=monthly`
- `GET /api/v1/analytics/cashflow?period=yearly`
- `GET /api/v1/analytics/category-breakdown?transaction_type=expense&period=monthly`
- `GET /api/v1/analytics/account-breakdown?period=monthly`

Supported `period` values: `daily`, `weekly`, `monthly`, `yearly`, `custom` (requires `start_date` and `end_date` ISO timestamps). Internal transfers are strictly excluded from income and expense totals.

---

## 4. Currency Formatting & Error Handling

- **Currency Formatting:** Default currency is `INR`. All monetary values are transmitted as fixed 2-decimal strings (`"125000.50"`) to preserve exact precision. Format in Flutter using `CurrencyFormatter.format(amount, currencyCode: currency)`.
- **Financial Error Codes:**
  - `400 insufficient_balance`: Source asset account lacks balance.
  - `400 currency_mismatch`: Account currency differs from transaction/transfer target currency.
  - `400 category_type_mismatch`: Selected category does not match `income`/`expense` type.
  - `400 account_not_active`: Target account is archived or closed.
  - `409 transaction_already_reversed`: Transaction was already reversed.
  - `409 account_has_financial_history`: Use archive (`PATCH`) instead of `DELETE`.

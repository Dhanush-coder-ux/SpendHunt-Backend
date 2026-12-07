# Flutter Integration Guide — Financial Management (Milestone 4)

This guide maps SpendHunt / FinPilot AI Flutter models and UI screens to the Milestone 4 REST endpoints (`/api/v1/*`).

## 1. Conventions & Headers

- **Authentication:** `Authorization: Bearer <access_token>` required on every route.
- **Currency:** ISO 4217 uppercase 3-letter code (`INR` default). Monetary amounts serialize as fixed-precision decimal strings (`"12500.00"`). Never parse with IEEE-754 `double` before formatting in financial calculations.
- **Idempotency:** Send a UUID v4 in `Idempotency-Key` header for:
  - `POST /api/v1/savings/goals/{goal_id}/contributions`
  - `POST /api/v1/loans/{loan_id}/payments`
  Safe retries return HTTP `200 OK` with `"message": "Idempotent replay"`; conflicting payloads with the same key return `409 Conflict`.

---

## 2. Budgets (`/api/v1/budgets`)

Matches Flutter `Budget` model (`alertThreshold` default `0.8`). Spending is computed dynamically via SQL over eligible **posted** `expense` transactions in `[start_date, end_date]` (excluding reversed transactions, income, and transfers).

- `GET /api/v1/budgets/overview?currency=INR` — Deduplicated total spend across overlapping active budgets (`deduplicated_total_spent` never double-counts a single transaction).
- `GET /api/v1/budgets?status=active&currency=INR&page=1&page_size=20`
- `POST /api/v1/budgets` — Validates sum of `categories[].allocated_amount <= total_amount` and expense-only categories.
- `GET /api/v1/budgets/{budget_id}`
- `PATCH /api/v1/budgets/{budget_id}`
- `DELETE /api/v1/budgets/{budget_id}`
- `GET /api/v1/budgets/{budget_id}/analytics` — Period-over-period comparison against previous window.
- `GET /api/v1/budgets/{budget_id}/transactions` — Posted expense transactions matching the budget.
- `POST /api/v1/budgets/{budget_id}/categories`
- `PATCH /api/v1/budgets/{budget_id}/categories/{allocation_id}`
- `DELETE /api/v1/budgets/{budget_id}/categories/{allocation_id}`

---

## 3. Savings Goals (`/api/v1/savings`)

Matches Flutter `SavingsGoal` and `GoalContribution` models.

- `GET /api/v1/savings/overview?currency=INR`
- `GET /api/v1/savings/goals`
- `POST /api/v1/savings/goals`
- `GET /api/v1/savings/goals/{goal_id}`
- `PATCH /api/v1/savings/goals/{goal_id}`
- `DELETE /api/v1/savings/goals/{goal_id}`
- `POST /api/v1/savings/goals/{goal_id}/contributions` — Supports commitment-only tracking (`execute_account_transfer=false`) OR atomic real `Transfer` (`execute_account_transfer=true` with `source_account_id` + `destination_account_id`).
- `GET /api/v1/savings/goals/{goal_id}/contributions`
- `GET /api/v1/savings/goals/{goal_id}/progress` — Required monthly savings and ETA date.

---

## 4. Investments (`/api/v1/investments`)

Matches Flutter `Investment` & `InvestmentType` (`stocks`, `mutual_funds`, `sip`, `gold`, `fixed_deposit`, `bonds`, `other`). Separate from cash bank accounts.

- `GET /api/v1/investments/portfolio?currency=INR` — Unrealized, realized, and total P&L.
- `GET /api/v1/investments/allocation?currency=INR` — Percentage allocation by asset type.
- `GET /api/v1/investments/performance?currency=INR` — Historical valuation curve.
- `GET /api/v1/investments` / `POST /api/v1/investments`
- `GET /api/v1/investments/{investment_id}` / `PATCH` / `DELETE` (archives holding)
- `POST /api/v1/investments/{investment_id}/transactions` (`buy`, `sell`, `sip`, `dividend`, `split`, `adjustment`)
- `GET /api/v1/investments/{investment_id}/transactions`
- `POST /api/v1/investments/{investment_id}/valuations` — Submit `user_provided` price or request `market_provider` (fails closed `502` if no live feed is configured).
- `GET /api/v1/investments/{investment_id}/valuations`

---

## 5. Loans & EMI (`/api/v1/loans`)

Matches Flutter `Loan` (`personal`, `home`, `vehicle`, `education`, `credit_card`, `other`) with exact `Decimal` reducing-balance & flat-rate schedules.

- `GET /api/v1/loans/overview?currency=INR`
- `POST /api/v1/loans/calculate-emi` — Stateless EMI, amortization schedule, and prepayment interest/tenure simulation.
- `GET /api/v1/loans` / `POST /api/v1/loans` / `GET /api/v1/loans/{loan_id}` / `PATCH` / `DELETE`
- `GET /api/v1/loans/{loan_id}/schedule`
- `POST /api/v1/loans/{loan_id}/payments` — Allocates interest & principal, reduces `outstanding_principal`, closes paid-off loans, and optionally records a double-entry `expense` transaction when `account_id` is provided.
- `GET /api/v1/loans/{loan_id}/payments`

---

## 6. Subscriptions & Notifications (`/api/v1/subscriptions`, `/api/v1/notifications`)

Subscriptions never auto-debit financial accounts silently; Celery reminders create `RecurringPayment` + `Notification` rows idempotently.

- `GET /api/v1/subscriptions/upcoming?days_ahead=30&currency=INR`
- `GET /api/v1/subscriptions/overview?currency=INR`
- `GET /api/v1/subscriptions` / `POST` / `GET /{id}` / `PATCH /{id}` / `DELETE /{id}`
- `POST /api/v1/subscriptions/{subscription_id}/{pause,resume,cancel}`
- `GET /api/v1/notifications`, `PATCH /api/v1/notifications/{notification_id}/read`, `POST /api/v1/notifications/read-all`

---

## 7. Extended Analytics (`/api/v1/analytics`)

- `GET /api/v1/analytics/budget-performance`
- `GET /api/v1/analytics/savings-progress`
- `GET /api/v1/analytics/investment-performance`
- `GET /api/v1/analytics/loan-liabilities`
- `GET /api/v1/analytics/recurring-expenses`
- `GET /api/v1/analytics/financial-obligations`

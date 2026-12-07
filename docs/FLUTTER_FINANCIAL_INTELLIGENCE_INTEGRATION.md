# Flutter Integration Guide — Financial Intelligence & Analytics (Milestone 5)

This guide covers Milestone 5 intelligence endpoints used by SpendHunt / FinPilot AI dashboard cards, Health Score gauge, AI Forecast & Spending Analysis screens, Insights cards, and Detailed Reports exports.

## 1. Financial Overview & Net Worth (`/api/v1/analytics`)

- `GET /api/v1/analytics/overview?period=monthly&currency=INR` — Unified overview returning cash flow (`total_income`, `total_expenses`, `net_cash_flow`, `savings_rate_percent`) AND balance sheet (`cash_and_bank_balance`, `credit_card_liabilities`, `investment_value`, `loan_outstanding`, `total_assets`, `total_liabilities`, `net_worth`, `budget_utilization_percent`, `recurring_obligations_monthly`).
- `GET /api/v1/analytics/net-worth?currency=INR` — Point-in-time net worth with month-over-month delta and missing valuation warnings.
- `GET /api/v1/analytics/net-worth/history?months=6&currency=INR` — Ledger + valuation-verified historical series (`data_status`: `"complete" | "partial_missing_valuations"`).
- `GET /api/v1/analytics/net-worth/breakdown?currency=INR` — Granular per-account, per-investment, and per-loan share breakdown.

## 2. Spending & Cash Flow Intelligence (`/api/v1/analytics`)

- `GET /api/v1/analytics/spending?period=monthly&currency=INR` — Total spent, previous-period comparison, top categories, and identified recurring merchants.
- `GET /api/v1/analytics/spending/trends?granularity=daily|weekly|monthly` — Time series with 3-bucket moving average.
- `GET /api/v1/analytics/spending/categories` — Category spending with previous-period deltas.
- `GET /api/v1/analytics/spending/merchants` — Merchant-wise expenses and `is_recurring_candidate` flags.
- `GET /api/v1/analytics/spending/anomalies` — Z-score outlier expense detection (`warning` / `critical`) returning `insufficient_data` when history is sparse.
- `GET /api/v1/analytics/cashflow` — Current period flows (`actual`, transfers excluded).
- `GET /api/v1/analytics/cashflow/history?months=6` — Monthly actual income, expenses, savings rate, and MoM delta.
- `GET /api/v1/analytics/cashflow/upcoming?days_ahead=30` — Estimated future loan EMIs + active subscriptions and obligation-to-income ratio.

## 3. Financial Health Score (`/api/v1/analytics/financial-health`)

- `GET /api/v1/analytics/financial-health?currency=INR` — Weighted score across 5 pillars (`savings_rate`, `emergency_fund`, `debt_to_income`, `budget_discipline`, `spending_consistency`), returning `status="insufficient_data"` when data is insufficient plus non-credit-score disclaimer.
- `GET /api/v1/analytics/financial-health/history?months=6` — Persisted monthly score history.

## 4. Forecasting & What-If Scenarios (`/api/v1/analytics/forecast`)

- `GET /api/v1/analytics/forecast?months_ahead=3&method=exponential_smoothing` (`simple_moving_average` also supported). Distinguishes `actual` vs `forecasted` points with uncertainty bounds.
- `GET /api/v1/analytics/forecast/expenses` — Expense forecast + category run-rates.
- `GET /api/v1/analytics/forecast/savings` — Projected savings capacity and active `SavingsGoal` ETA estimates.
- `POST /api/v1/analytics/forecast/scenario` — Simulates `expense_reduction_percent`, `category_cuts`, `extra_monthly_income`, and `extra_monthly_debt_payment`.

## 5. Rule-Based Insights (`/api/v1/insights`)

- `GET /api/v1/insights?currency=INR&refresh=true` — Evaluates and returns deduplicated insights (`category_spending_increase`, `budget_threshold_approaching`, `budget_exceeded`, `recurring_expenses_summary`, `savings_pace_below_target`, `loan_payment_attention`, `investment_valuation_change`).
- `GET /api/v1/insights/{insight_id}`
- `PATCH /api/v1/insights/{insight_id}/read`

## 6. Financial Reports & Exports (`/api/v1/reports`)

- `POST /api/v1/reports` — Queues async generation (`report_type`: `weekly|monthly|quarterly|yearly`, `export_format`: `pdf|csv|json`), returning `202 Accepted`.
- `GET /api/v1/reports` — Paginated report job list.
- `GET /api/v1/reports/{report_id}` — Poll status (`pending|processing|completed|failed`) and structured `summary_json`.
- `GET /api/v1/reports/{report_id}/download` — Downloads generated PDF, CSV, or JSON artifact strictly for the report owner.

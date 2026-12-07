# Frontend-to-Backend API Contract Matrix (Audited & Hardened)

**Date:** December 7, 2026  
**Base Prefix:** `/api/v1`

---

## 1. Authentication & User Profile
| Screen / Flow | Flutter Repository Method | Backend Endpoint | Verification Status |
| :--- | :--- | :--- | :--- |
| Register | `AuthRepository.register` | `POST /auth/register` | Audited & verified |
| Sign In / Token Refresh | `AuthRepository.login` / `ApiClient` interceptor | `POST /auth/login`, `POST /auth/refresh` | Single-flight refresh tested |
| Logout / Sessions | `AuthRepository.logout`, `listSessions`, `revokeSession` | `POST /auth/logout`, `GET /auth/sessions`, `DELETE /auth/sessions/{id}` | Audited |
| Profile & Preferences | `AuthRepository.getProfile`, `updateProfile`, `updatePreferences` | `GET /users/profile`, `PATCH /users/profile`, `PATCH /users/preferences` | Audited |

## 2. Accounts, Transactions & Categories (M3)
| Screen / Flow | Flutter Method | Backend Endpoint | Status After Audit |
| :--- | :--- | :--- | :--- |
| Accounts CRUD | `TransactionsRepository.listAccounts`, `createAccount`, `updateAccount`, `deleteAccount` | `GET /accounts`, `POST /accounts`, `PATCH /accounts/{id}`, `DELETE /accounts/{id}` | Edit button + awaited Delete + backend cache invalidation added |
| Transactions & Transfers | `TransactionsRepository.listTransactions`, `createTransaction`, `createTransfer`, `updateTransaction`, `deleteTransaction` | `GET/POST /transactions`, `POST /transactions/transfer`, `PATCH /transactions/{id}`, `DELETE /transactions/{id}` | Awaited reversal/delete + error handling fixed |
| Categories CRUD | `TransactionsRepository.listCategories`, `createCategory`, `updateCategory`, `deleteCategory` | `GET/POST /categories`, `PATCH /categories/{id}`, `DELETE /categories/{id}` | Fixed `updateCategoryApi` + awaited Delete + default-category guard |

## 3. Financial Management (M4)
| Screen / Flow | Flutter Method | Backend Endpoint | Status After Audit |
| :--- | :--- | :--- | :--- |
| Budgets CRUD | `ManagementRepository.listBudgets`, `createBudget`, `updateBudget`, `deleteBudget` | `GET/POST /budgets`, `PATCH /budgets/{id}`, `DELETE /budgets/{id}` | Fixed duplicate POST on Edit -> `PATCH /budgets/{id}` + Edit icon + awaited Delete |
| Savings Goals CRUD | `ManagementRepository.listGoals`, `createGoal`, `updateGoal`, `deleteGoal`, `addGoalContribution` | `GET/POST /savings/goals`, `PATCH /savings/goals/{id}`, `DELETE /savings/goals/{id}`, `POST .../contributions` | Fixed Edit `PATCH`, awaited contributions & delete |
| Investments CRUD | `ManagementRepository.listInvestments`, `createInvestment`, `updateInvestment`, `addInvestmentValuation`, `deleteInvestment` | `GET /investments?status=active`, `POST /investments`, `PATCH /investments/{id}`, `POST .../valuations`, `DELETE /investments/{id}` | Fixed metadata `PATCH`, `status=active` list filter, analytics cache invalidation, awaited Delete |
| Loans & EMIs CRUD | `ManagementRepository.listLoans`, `createLoan`, `updateLoan`, `recordLoanPayment`, `deleteLoan`, `calculateEmi` | `GET/POST /loans`, `PATCH /loans/{id}`, `POST /loans/{id}/payments`, `DELETE /loans/{id}`, `POST /loans/calculate-emi` | Added `updateLoan` `PATCH`, wired Edit Loan, awaited EMI/Delete |
| Subscriptions CRUD | `ManagementRepository.listSubscriptions`, `createSubscription`, `updateSubscription`, `cancelSubscription`, `pause/resume`, `deleteSubscription` | `GET/POST /subscriptions`, `PATCH /subscriptions/{id}`, `POST .../cancel`, `DELETE /subscriptions/{id}` | Added `updateSubscription` `PATCH`, fixed dropdown crash on Edit, awaited Cancel/Delete |

## 4. Analytics, Reports & Intelligence (M5 & M8)
| Screen / Flow | Flutter Method | Backend Endpoint | Status After Audit |
| :--- | :--- | :--- | :--- |
| Overview, Net Worth, Spending, Cash Flow | `AnalyticsRepository.getNetWorth`, `getNetWorthHistory`, `getCashFlowHistory`, `getCategoryBreakdown`, `getSpendingAnomalies` | `GET /analytics/overview`, `/net-worth`, `/net-worth/history`, `/cashflow/history`, `/spending/categories`, `/spending/anomalies` | Auto-refreshes after financial mutations |
| Financial Health & Forecast | `AnalyticsRepository.getFinancialHealth`, `getFinancialForecast`, `getInsights` | `GET /analytics/financial-health`, `/analytics/forecast`, `/analytics/insights` | Fixed `insufficient_data` UI leakage cleanly |
| Reports Export | `AnalyticsRepository.generateReport`, `listReports` | `POST /reports/generate`, `GET /reports` | Audited |
| Recommendations, Simulations, Action Plans | `RecommendationsRepository.*` | `/recommendations/*`, `/financial-simulations/*`, `/action-plans/*` | Checked accept, dismiss, simulate, delete, plan checklist CRUD |

## 5. AI Assistant, Document OCR & Hybrid RAG (M6 & M7)
| Screen / Flow | Flutter Method | Backend Endpoint | Status After Audit |
| :--- | :--- | :--- | :--- |
| AI Streaming & Fallback Chat | `AIRepository.streamChat`, `sendChat` | `POST /ai/chat/stream`, `POST /ai/chat` | Single logical `Idempotency-Key`, concurrency guard, in-place placeholder replacement, EOF flush, Markdown view |
| Conversations & Approvals | `AIRepository.listConversations`, `updateConversation`, `deleteConversation`, `getConversationMessages`, `approveAction`, `rejectAction` | `/ai/conversations*`, `/ai/actions/{id}/approve|reject` | Audited & deduplicated |
| Documents & OCR | `DocumentsRagRepository.uploadDocument`, `listDocuments`, `getExtraction`, `reviewExtraction`, `proposeTransactionFromDocument`, `reprocessDocument`, `deleteDocument` | `POST /documents/upload`, `GET /documents*`, `POST .../review`, `POST .../propose-transaction`, `POST .../reprocess?process_sync=true`, `DELETE /documents/{id}` | HEIC parity, sync reprocess refresh, Delete confirmation, HITL error handling |
| Knowledge & Private RAG | `DocumentsRagRepository.askRag`, `listKnowledgeSources` | `POST /rag/ask`, `GET /rag/sources` | Strict corpus separation + `MarkdownMessageView` rendering |

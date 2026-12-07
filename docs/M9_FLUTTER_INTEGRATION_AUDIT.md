# FinPilot AI — Milestone 9 Flutter Integration Audit

**Inspected Repository:** `d:\expense tracker` (`pubspec.yaml`: `finpilot_ai`, Flutter `3.41.9`, Dart `3.11.5`)

## 1. Existing Architecture & Findings

- **State Management:** `flutter_riverpod` (`^2.6.1`) with `StateNotifierProvider` (`financeProvider`, `aiAssistantProvider`, `notificationProvider`).
- **Routing:** `go_router` (`^17.5.0`) in [lib/app/router.dart](file:///d:/expense%20tracker/lib/app/router.dart) with `ShellRoute` (`ResponsiveScaffold`, `AppBottomNavigation`, `AppSidebar`) for 5 primary tabs (`/dashboard`, `/transactions`, `/budgets`, `/ai`, `/profile`) plus deep subroutes.
- **Design System (Preserve Strictly):** "Night Sands" palette in [lib/app/theme/app_colors.dart](file:///d:/expense%20tracker/lib/app/theme/app_colors.dart) (`#574A24` deep olive/forest, `#80775C` taupe/sage, `#CBBD93` warm sand, `#FAE8B4` light sand cream, `#F7F5EE` light bg, `#18150D` dark bg).
- **Local Persistence & Networking:** Only `shared_preferences` (`^2.5.6`) installed. **Zero HTTP client**, **zero secure token storage**, **zero DTO `fromJson`/`toJson` serializers**, and **zero backend calls** exist currently — 100% of screens operate on `InitialData` (`lib/core/mock_data/initial_data.dart`) and local `Future.delayed(...)` stubs.
- **Dependencies Required for M9:** `dio` (centralized API client + interceptors + multipart upload progress + SSE stream + cancellation), `flutter_secure_storage` (encrypted JWT storage), `file_picker` (PDF/DOCX/TXT/CSV document uploads alongside existing `image_picker`), and `http_parser` / `flutter_test` mocks.

## 2. Screen-by-Screen Integration Matrix

| Feature / Screen | Current State | Integration Gap & Required M9 Work | Target Backend APIs |
| :--- | :--- | :--- | :--- |
| `SpendHuntIntroPage`, `OnboardingScreen`, `SplashScreen` | UI Complete | Preserve animations & responsive UX cleanly | — |
| `SignInScreen`, `RegisterScreen` | Mock `Future.delayed(700ms)` stub | Connect real JWT auth, secure storage, forgot/reset/verify password, router auth guard | `/api/v1/auth/*` (M2) |
| `FinancialSetupScreen` | Updates local `UserProfile` only | Persist profile & currency/income/goal preferences to backend + bootstrap data | `/api/v1/users/profile`, `/preferences` (M2) |
| `DashboardScreen`, `HomeScreen` & Dashboard Widgets | Reads `InitialData` & client math | Hydrate from `/analytics/overview`, `/net-worth`, `/notifications`, plus pull-to-refresh & error states | `/api/v1/analytics/overview`, `/net-worth` (M5) |
| `AccountsOverviewScreen`, `AddAccountScreen`, `AccountDetailsScreen` | Local list mutation only | CRUD via `/api/v1/accounts*`, backend-verified balances, archive support | `/api/v1/accounts*` (M3) |
| `TransactionsScreen`, `AddTransactionScreen`, `TransactionDetailsScreen`, `CategoriesScreen` | Client math updates account balances | Pagination, search/filters, categories CRUD, transaction create/update/reverse, atomic transfers without client balance math | `/api/v1/transactions*`, `/categories*` (M3) |
| `BudgetsOverviewScreen`, `CreateBudgetScreen`, `BudgetDetailsScreen` | Client budget spend sum | Connect `/budgets/overview`, backend utilization %, threshold alerts, create/edit/delete | `/api/v1/budgets*` (M4) |
| `SavingsGoalsScreen`, `CreateGoalScreen`, `GoalDetailsScreen` | Client contribution math | Connect `/savings/overview`, goals CRUD, idempotent contributions + progress ETAs | `/api/v1/savings*` (M4) |
| `InvestmentsScreen`, `AddInvestmentScreen`, `InvestmentDetailsScreen` | Client return computation | Connect `/investments/portfolio`, holdings CRUD, transactions, valuation history & non-guaranteed warning | `/api/v1/investments*` (M4) |
| `LoansScreen`, `AddLoanScreen`, `LoanDetailsScreen` | Client EMI math | Connect `/loans/overview`, loans CRUD, amortization schedule, idempotent repayments | `/api/v1/loans*` (M4) |
| `SubscriptionsScreen`, `AddSubscriptionScreen`, `SubscriptionDetailsScreen` | Local state only | Connect `/subscriptions/overview`, upcoming renewals, CRUD, pause/resume/cancel | `/api/v1/subscriptions*` (M4) |
| `ReportsOverviewScreen`, `DetailedReportsScreen` | Mock `Future.delayed` download | Connect analytics overview, generate PDF/CSV reports, trigger binary download & status polling | `/api/v1/analytics/*`, `/reports*` (M5) |
| `AISpendingAnalysisScreen` | Local `catMap` calculation | Connect `/analytics/spending`, `/spending/categories`, `/spending/anomalies` | `/api/v1/analytics/spending*` (M5) |
| `AIForecastScreen` | Hardcoded `* 1.15` & mock slider | Connect `/analytics/forecast`, `/analytics/forecast/scenario`, and M8 `WhatIfSimulation` | `/api/v1/analytics/forecast*`, `/financial-simulations` (M5/M8) |
| `FinancialHealthScreen` | Hardcoded `84 / 100` | Connect `/analytics/financial-health` 5-pillar score, components & disclaimer | `/api/v1/analytics/financial-health*` (M5) |
| `AIAssistantScreen` | Local `if/else` canned replies | Connect `/ai/conversations*`, `/ai/chat/stream` SSE + `/ai/chat`, RAG citations & HITL `/ai/actions/{id}/approve|reject` cards | `/api/v1/ai/*`, `/rag/*` (M6/M7) |
| `ReceiptScannerScreen` | `Future.delayed` fake `Nature's Basket` | Real multipart upload (image/PDF/DOCX/TXT/CSV), `/documents` library, OCR extraction + warnings review, `/propose-transaction` -> HITL approval | `/api/v1/documents/*`, `/ai/actions/*` (M7) |
| **Missing M7 UI** — Document Library & Knowledge RAG Q&A | Missing | Add Document Library & RAG Knowledge Explorer integrated cleanly into Receipt/AI flow | `/api/v1/documents*`, `/api/v1/rag/*` (M7) |
| **Missing M8 UI** — Recommendations Feed & Preferences | Missing | Add Recommendations screen (overview, priority rationale, accept/dismiss/feedback, preferences) + Dashboard card | `/api/v1/recommendations/*` (M8) |
| **Missing M8 UI** — What-If Simulator (All 9 Scenarios) | Partial UI on Forecast screen | Dedicated interactive What-If Simulator supporting all 9 backend scenarios & saved scenarios | `/api/v1/financial-simulations*` (M8) |
| **Missing M8 UI** — Financial Action Plans | Missing | Multi-step checklist plans screen (create, add/complete/skip/delete items, server `progress_percentage`) | `/api/v1/action-plans*` (M8) |
| `NotificationsScreen` | `InitialData.notifications` | Connect `GET /notifications`, `PATCH /{id}/read`, `POST /read-all` (remove unsupported client clear-all DELETE claim) | `/api/v1/notifications*` (M4/M7/M8) |
| `UserProfileScreen`, `SettingsScreen` | Local profile & prefs toggles | Connect `/users/profile`, `/users/preferences`, `/users/sessions*`, `/auth/change-password`, `/auth/logout*` | `/api/v1/users/*`, `/auth/*` (M2) |

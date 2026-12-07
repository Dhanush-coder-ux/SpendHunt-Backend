# FinPilot AI — Milestone 9 Release Readiness Checklist

**Status:** **READY FOR STAGING / QA VERIFICATION (Flutter M9 Integration Complete)**  
**Note:** M10 (Production Hardening, Monitoring, CI/CD, Deployment Pipelines) has intentionally NOT been started.

---

## 1. Functional & Integration Readiness

| Area | Status | Notes |
| :--- | :--- | :--- |
| **M2 Auth & User Profile/Settings** | Verified | Empty default credentials, strong password validation, encrypted `TokenStorage`, single-flight `/auth/refresh`, active session revocation, password change/reset, email verification. |
| **M3 Accounts, Categories, Transactions & Transfers** | Verified | UUID-backed requests, `Idempotency-Key` on mutations, pagination + pull-to-refresh, authoritative backend ledger balance refreshes. |
| **M4 Budgets, Savings, Investments, Loans & Subscriptions** | Verified | Real backend CRUD, budget SQL spend metrics, goal contributions, EMI recording, subscription lifecycle controls, real `/notifications` read state. |
| **M5 Analytics, Health, Forecasting & Reports** | Verified | Dashboard, Net Worth, Health Score, Spending Breakdown & Anomalies, Forecast confidence/disclaimers, async `202` PDF/CSV export polling + download. |
| **M6 AI Assistant & HITL Approvals** | Verified | Real SSE `/ai/chat/stream` with `/ai/chat` fallback, stop streaming, conversation management, citations, and explicit `Approve`/`Reject` HITL confirmation cards. |
| **M7 Multimodal OCR & Hybrid RAG** | Verified | Multi-format upload (`image_picker` + `file_picker` v13), OCR review & warnings, HITL receipt-to-transaction proposal (never auto-posted), Hybrid RAG search/ask (`/rag`) with abstention notices. |
| **M8 Recommendations, What-If Simulator & Action Plans** | Verified | Explainable recommendations + feedback, all 9 What-If simulation scenarios, Action Plans progress & checklist synchronization. |

---

## 2. Runtime Build Configuration Needed for Devices/Staging
When launching or building APKs/IPAs against a running `finpilot-backend` server:
- **Android Emulator (Local Dev):** Default points automatically to `http://10.0.2.2:8000/api/v1`.
- **Desktop / iOS Simulator (Local Dev):** Default points to `http://localhost:8000/api/v1`.
- **Physical Device on LAN / Staging / Production:** Pass explicit backend base URL via Dart define:
  ```bash
  flutter run --dart-define=FINPILOT_ENV=staging --dart-define=API_BASE_URL=https://<your-staging-host>/api/v1
  ```

---

## 3. Known Upstream Contract Boundaries (Documented in `M9_API_CONTRACT_MATRIX.md`)
1. `NotificationsScreen` clear-all maps to `POST /notifications/read-all` because the backend exposes no `DELETE /notifications` bulk-delete route.
2. `ActionPlansScreen` archives plans via `PATCH /action-plans/{id}` (`status: archived`) because no `DELETE /action-plans/{id}` route exists.
3. End-to-end physical-device QA against a live Gemini API key / live SMTP mail server awaits environment credentials in staging (M10 scope).

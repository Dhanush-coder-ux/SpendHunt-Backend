# Integration Audit Bug Fix Changelog

**Date:** December 7, 2026  

---

## Summary of Code Changes

### Backend (`finpilot-backend`)
1. `app/modules/ai_agents/prompts/system_prompts.py`
   - Added explicit rules prohibiting raw internal snake_case enum tokens (`insufficient_data`, `not_evaluated`, `needs_attention`) in user-facing output and instructing structured Markdown formatting with `---` separated disclaimers.
2. `app/modules/ai_agents/agents/health_agent.py`
   - Replaced literal `'insufficient_data'` string in `_fallback()` with user-friendly Markdown explaining missing data reasons and next steps while preserving the 5-pillar model and disclaimer.
   - Separated fallback/injected disclaimer with `\n\n---\n\n### Important Disclaimer\n`.
3. `app/modules/ai_agents/agents/forecast_agent.py`
   - Replaced literal `'insufficient_data'` string in `_fallback()` with clear historical-observation guidance, recurring baseline, and formatted disclaimer.
4. `app/modules/accounts/service.py`
   - Added `await invalidate_analytics_for_user(user_id)` inside `update_account()` and `delete_account()`.
5. `app/modules/investments/service.py`
   - Added `await invalidate_analytics_for_user(user_id)` inside `update_investment()` and `delete_investment()`.
6. `tests/conftest.py`
   - Pinned `GEMINI_API_KEY=""` and `OCR_PROVIDER="rapidocr"` inside `test_settings` so offline isolated pytest runs never leak `.env` live keys into unit/API suites.
7. `tests/api/test_audit_regressions.py`
   - Added regression tests covering AI idempotency replay without duplicate DB messages, friendly health/forecast messaging, full CRUD PATCH/DELETE + cross-user isolation, and PDF/PNG upload + OCR + tenant isolation.

### Flutter Frontend (`lib` & `test`)
1. `lib/core/network/api_client.dart`
   - Updated `postSseStream()` to flush remaining `leftover` line and `dataBuffer` at stream EOF and preserve multi-line `data:` chunks cleanly.
2. `lib/features/ai_assistant/data/ai_repository.dart`
   - Added optional `idempotencyKey` parameter to `sendChat()` and `streamChat()` so one logical request shares one key across SSE streaming and fallback HTTP POST.
3. `lib/core/providers/ai_assistant_provider.dart`
   - Added single-flight concurrency guard (`_activeRequestId` + `state.isTyping`), shared `idempotencyKey` across SSE + `/ai/chat` fallback, `replaceId` in-place replacement in `_upsertAssistantMessage()` to prevent duplicate assistant bubbles, conversation-switch cancellation/isolation guards, `_dedupeMessages()`, and explicit `retryLastMessage()`.
4. `lib/shared/widgets/markdown_message_view.dart`
   - Created zero-dependency Night-Sands-themed Markdown renderer supporting `#`–`####` headings, bold/italic, inline code, fenced code blocks, bulleted/numbered lists, blockquotes, horizontal dividers (`---`), links, and GFM tables.
5. `lib/features/ai_assistant/screens/ai_assistant_screen.dart`
   - Replaced plain `Text(msg.content)` in assistant bubbles with `MarkdownMessageView`.
   - Disabled suggestion/follow-up chips during `isTyping` and added explicit `Retry` button on the error banner.
6. `lib/features/ai_assistant/screens/financial_health_screen.dart` & `ai_forecast_screen.dart`
   - Replaced raw `insufficient_data` / `NONE` fallback badges with `'DATA NEEDED'` / friendly tier labels and `'BUILDING HISTORY'`.
7. `lib/features/budgets/data/management_repository.dart` & `lib/core/providers/finance_provider.dart`
   - Added `updateLoan()` (`PATCH /loans/{id}`) and `updateSubscription()` (`PATCH /subscriptions/{id}`), added `'status': 'active'` filter on `listInvestments()`, added `update*Api()` methods (`Budget`, `Goal`, `Investment`, `Loan`, `Subscription`, `Category`), and connected `onBackendMutation` to refresh `analyticsProvider`.
8. `lib/features/budgets/screens/create_budget_screen.dart`, `create_goal_screen.dart`, `add_investment_screen.dart`, `add_loan_screen.dart`, `add_subscription_screen.dart`, `categories_screen.dart`
   - Connected all Edit paths to `PATCH` endpoints, guarded `AddSubscriptionScreen` category/account dropdown values, hid Edit/Delete on default system categories, and awaited API calls with `ApiException` error handling.
9. `lib/features/accounts/screens/account_details_screen.dart`, `transaction_details_screen.dart`, `budget_details_screen.dart`, `goal_details_screen.dart`, `investment_details_screen.dart`, `loan_details_screen.dart`, `subscription_details_screen.dart`
   - Added Edit buttons to `AccountDetailsScreen` and `BudgetDetailsScreen`, guarded empty lookups with `.firstOrNull`, and updated all Delete / Cancel / EMI / Goal contribution actions to `await` backend APIs and surface `ApiException` errors without prematurely popping.
10. `lib/features/receipt_scanner/data/documents_rag_repository.dart`, `documents_rag_provider.dart`, `receipt_scanner_screen.dart`, `knowledge_rag_screen.dart`
    - Added `'heic'` extension parity in file picker, enabled `process_sync=true` on reprocess with automatic active extraction refresh, added confirmation dialog + `ApiException` error handling around HITL actions & delete/reprocess, and rendered RAG answers with `MarkdownMessageView`.
11. `test/spendhunt_ai_icon_test.dart` & `test/audit_regression_test.dart`
    - Updated `_FakeAIRepository` signature and added Flutter widget/provider integration tests covering all 4 primary issues.

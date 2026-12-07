# FinPilot AI — Architecture Guide (Milestone 6)

## 1. Execution Flow

```
Flutter App
  -> FastAPI AI Router (/api/v1/ai/*, JWT + Redis Rate Limit)
    -> AIApplicationService
      -> LangGraph StateGraph (thread_id = "user:{user_id}:conv:{conversation_id}")
        -> load_conversation
        -> classify_intent (prompt-injection check + deterministic router + optional LLM tie-breaker)
        -> conditional route -> SINGLE domain agent (expense | budget | savings | investment | debt | health | forecast | report | general)
          -> allowlisted read-only StructuredTools (user_id bound strictly from JWT)
          -> authoritative M3-M5 services / FinancialIntelligenceFacade
          -> GeminiLLMProvider (sanitized VERIFIED_DATA, graceful fallback on unavailability)
        -> validate_response (secret scrubbing + domain disclaimers)
        -> persist_conversation (AIConversation, AIMessage, AIProposedAction, AIUsageLog + AsyncPostgresSaver)
```

## 2. Read-Only Safety & Human-in-the-Loop Approvals

- **No Direct LLM Writes:** Tools are strictly read-only. If a user requests creating a budget or savings goal, the agent generates a validated `AIProposedAction(status="pending")` returned in `proposed_action`. Execution happens ONLY after authenticated `POST /api/v1/ai/actions/{action_id}/approve`, which re-validates ownership, schema, and state under row locking (`FOR UPDATE`) and logs to `audit_logs`.
- **Untrusted Financial Records:** Merchant names and descriptions retrieved from PostgreSQL are scrubbed via `sanitize_untrusted_structure` before entering LLM prompts.
- **Per-Tenant Isolation:** Tool closures bind `user_id` exclusively from verified JWT `AuthContext`, LangGraph checkpoints namespace `thread_id` by `user:{user_id}:conv:{conversation_id}`, and conversation/action queries enforce `user_id` filters.

## 3. Storage & Caching Hardening (From M5 Review)

- Reports now use pluggable `ReportStorageProvider` (`LocalReportStorageProvider` for dev, `S3ReportStorageProvider` via AWS SigV4 when `STORAGE_*` vars are configured).
- Analytics cache invalidation now covers budgets, savings, subscriptions, and loans metadata in addition to accounts, transactions, investments, and loan repayments.
- Historical Net Worth flags pre-opening backdated entries cleanly without fabricating opening balances.

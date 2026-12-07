# ADR 0005: LangGraph Multi-Agent Orchestration, Gemini Integration & HITL Safety

## Status
Accepted (Milestone 6)

## Decisions

1. **LLMProvider Abstraction (`app/core/ai/`):**
   - `GeminiLLMProvider` wraps `langchain-google-genai`'s `ChatGoogleGenerativeAI` (`gemini-2.5-flash` default via `GEMINI_MODEL`), mapping quota/rate-limit (`429`) and timeout errors cleanly and falling back to deterministic tool-grounded summaries when unconfigured (`UnconfiguredLLMProvider`) or unavailable.

2. **LangGraph Conditional Routing (`app/modules/ai_agents/graph.py`):**
   - `StateGraph(FinPilotGraphState)` classifies intent and routes strictly to a single specialized agent (`expense_agent`, `budget_agent`, `savings_agent`, `investment_agent`, `debt_agent`, `health_agent`, `forecast_agent`, `report_agent`, or `general_response`), preventing unnecessary multi-agent fan-out and LLM arithmetic.

3. **Read-Only Tool Closures & Strict Allowlists:**
   - All 15 LangChain `StructuredTool`s close over verified JWT `user_id` and delegate solely to existing application services (`FinancialIntelligenceFacade`, `FinancialSummaryService`, `BudgetService`, `SavingsService`, `InvestmentService`, `LoanService`, `FinancialReportService`). Arbitrary SQL is impossible, and `AGENT_TOOL_ALLOWLIST` blocks cross-domain tool calls.

4. **Separation of Application Conversations & LangGraph Checkpoints:**
   - User-facing conversations, messages, action proposals, and usage telemetry persist in `ai_conversations`, `ai_messages`, `ai_proposed_actions`, and `ai_usage_logs` (`0006_ai_intelligence_layer`).
   - LangGraph execution checkpoints persist separately in `AsyncPostgresSaver` (`MemorySaver` on SQLite tests) under tenant-isolated `thread_id = "user:{user_id}:conv:{conversation_id}"`.

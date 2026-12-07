# AI Response Rendering & Financial Health Guidance Report

**Date:** December 7, 2026  
**Scope:** `lib/shared/widgets/markdown_message_view.dart`, `lib/features/ai_assistant/screens/ai_assistant_screen.dart`, `lib/features/ai_assistant/screens/financial_health_screen.dart`, `lib/features/ai_assistant/screens/ai_forecast_screen.dart`, `lib/features/receipt_scanner/screens/knowledge_rag_screen.dart`, `finpilot-backend/app/modules/ai_agents/prompts/system_prompts.py`, `health_agent.py`, `forecast_agent.py`

---

## 1. Issues Resolved

### A. Raw Markdown Displayed in AI Chat & RAG Bubbles
- **Root Cause:** Both `AIAssistantScreen` (`lib/features/ai_assistant/screens/ai_assistant_screen.dart:278`) and `KnowledgeRagScreen` (`lib/features/receipt_scanner/screens/knowledge_rag_screen.dart:178`) rendered AI output using plain `Text(...)` widgets. Headings (`###`), bold emphasis (`**text**`), horizontal rules (`---`), bullet lists, inline code, and tables appeared with raw Markdown syntax visible.
- **Fix:** Implemented a zero-dependency Night-Sands-themed Markdown renderer (`MarkdownMessageView` in `lib/shared/widgets/markdown_message_view.dart`) supporting:
  - Headings (`#` through `####`) styled with Deep Forest / Golden Yellow contrast hierarchy
  - Horizontal rules (`---`, `***`, `___`) rendered as subtle themed `Divider`s
  - Unordered bullet lists and ordered numbered lists
  - Blockquotes with Bronze / Golden Yellow left accent borders
  - Inline formatting (`***bold italic***`, `**bold**`, `__bold__`, `*italic*`, `` `code` ``, `[label](url)`) with safe handling of unclosed streaming delimiters
  - Fenced code blocks and horizontally scrollable GFM tables
  - Automatic stripping of accidental outer ```` ```markdown ```` fences
- Wired `MarkdownMessageView` into assistant bubbles in `AIAssistantScreen` and RAG answers in `KnowledgeRagScreen`.

### B. Raw Internal Enum `insufficient_data` Exposed to Users
- **Root Cause:**
  1. Backend `health_agent.py` line 25 directly returned: `"Financial health status is currently 'insufficient_data' (...)"`.
  2. Backend `forecast_agent.py` line 27 directly returned: `"Forecast status is 'insufficient_data' (0 active historical months)..."`.
  3. Backend `system_prompts.py` did not instruct Gemini to avoid leaking raw snake_case enum identifiers from `VERIFIED_DATA`.
  4. Flutter `FinancialHealthScreen` line 25 fell back to `insufficient_data` formatted as `'INSUFFICIENT DATA'`, and `AIForecastScreen` line 102 showed raw `'NONE'` confidence when insufficient history existed.
- **Fix:**
  - Updated `_BASE_SAFETY` in `finpilot-backend/app/modules/ai_agents/prompts/system_prompts.py` with explicit rules prohibiting raw snake_case enum tokens (`insufficient_data`, `not_evaluated`, `needs_attention`, JSON keys) in user-facing replies and instructing structured Markdown formatting with `---` separated disclaimers.
  - Updated `health_agent.py` and `forecast_agent.py` fallbacks + disclaimer spacing (`\n\n---\n\n### Important Disclaimer\n...`) to explain missing data reasons concisely, outline clear next steps (e.g., recording at least 3 posted transactions / adding an active account), preserve the authoritative 5-pillar model and non-credit-score disclaimer, and never invent scores or projections.
  - Updated `FinancialHealthScreen` (`DATA NEEDED` / friendly tier mapping) and `AIForecastScreen` (`BUILDING HISTORY` badge) while preserving backend M5 enum contracts (`"status": "insufficient_data"`).

---

## 2. Verification Summary

- `MarkdownMessageView` widget tests and `AIAssistantScreen` integration tests verify headings, bold text, bulleted/numbered lists, inline code, tables, and `Divider` render cleanly without leaking raw `###`, `**`, or `---` tokens.
- `FinancialHealthScreen` and `AIForecastScreen` widget tests verify `DATA NEEDED` / `BUILDING HISTORY` labels and zero occurrences of literal `insufficient_data`.

# AI Duplicate Response Root Cause & Fix Report

**Date:** December 7, 2026  
**Scope:** Flutter (`lib/core/providers/ai_assistant_provider.dart`, `lib/core/network/api_client.dart`, `lib/features/ai_assistant/data/ai_repository.dart`, `lib/features/ai_assistant/screens/ai_assistant_screen.dart`) & FastAPI (`app/modules/ai/service.py`)  

---

## 1. Executive Summary

The AI Assistant exhibited duplicate assistant messages for a single user prompt. Deep tracing across the Flutter client state machine, SSE transport, retry/fallback handler, and FastAPI persistence pipeline uncovered **five interacting root causes** — topped by an ID mismatch between streamed `delta` chunks and the `done` payload that caused every completed SSE stream to append a second identical assistant message.

---

## 2. Root Causes Identified

### Root Cause 1 — Stream Placeholder ID vs. Persisted DB UUID Mismatch (Primary Bug)
In `lib/core/providers/ai_assistant_provider.dart`:
- During SSE `delta` chunks, `_upsertAssistantMessage` inserted a message using a temporary client-generated ID:
  `streamMsgId = 'ast_${DateTime.now().millisecondsSinceEpoch}'`.
- When the `done` event arrived, `_buildMessageFromResponse(evt.data, streamMsgId)` built the final `AIMessage` using `evt.data['message_id']` (the PostgreSQL UUID string), and called `_upsertAssistantMessage(reply)`.
- `_upsertAssistantMessage` searched `state.messages.indexWhere((m) => m.id == msg.id)`. Because `'uuid-...' != 'ast_...'`, `indexWhere` returned `-1` and **appended a second copy of the same assistant response**.

### Root Cause 2 — Missing Concurrency Guard & Premature Cancellation on Double-Submit
- `AIAssistantNotifier.sendMessage()` did not check `state.isTyping` or an active request lock (`_activeRequestId`), and `AIAssistantScreen` suggestion/follow-up chips were clickable while a request was in flight.
- Rapid double-taps cancelled the client `CancelToken` while the first backend HTTP request had already entered LangGraph / committed to PostgreSQL, then issued a second request that persisted another user/assistant message pair.

### Root Cause 3 — Separate Idempotency Keys Between SSE Stream and `/ai/chat` Fallback
- `AIRepository.streamChat()` and `AIRepository.sendChat()` each generated an independent `IdempotencyUtils.newUuidV4()`.
- If `/ai/chat/stream` ended without receiving a `delta` event after the server had already executed and persisted the turn, the fallback `/ai/chat` sent a **different** `Idempotency-Key`, bypassing `AIRepository.get_latest_message_by_client_key()` and executing LangGraph a second time.

### Root Cause 4 — Unflushed Final SSE Event Buffer at Stream EOF
- `ApiClient.postSseStream()` (`lib/core/network/api_client.dart`) only emitted an `SseEvent` when encountering a blank line (`line.isEmpty`).
- If the HTTP response body closed without a final trailing newline or blank separator line, the last `leftover` / `dataBuffer` (`done` event) was silently dropped, leaving a stream placeholder unresolved or triggering fallback.

### Root Cause 5 — Cross-Conversation Race Conditions on Conversation Switch
- `AIAssistantNotifier.selectConversation()` did not cancel an active stream or check `_activeRequestId` / `activeConversationId` before applying chunks, allowing late events or fetched history to race with active state.

---

## 3. Implemented Fixes

1. **In-Place Placeholder Replacement & Deduplication (`ai_assistant_provider.dart`):**
   - Updated `_upsertAssistantMessage(AIMessage msg, {String? replaceId})` to match either `existing.id == msg.id` OR `existing.id == replaceId`, replacing the placeholder in-place and dropping any secondary duplicate entry.
   - Added `_dedupeMessages(List<AIMessage>)` when loading conversation history via `selectConversation()`.
2. **Single-Flight Concurrency Guard & Explicit Retry (`ai_assistant_provider.dart`, `ai_assistant_screen.dart`):**
   - Added `_activeRequestId` + early guard `if (state.isTyping || _activeRequestId != null) return;` inside `sendMessage()`.
   - Disabled suggestion chips and follow-up taps while `aiState.isTyping` is `true`, and checked `isTyping` inside `_sendMessage()`.
   - Added explicit `retryLastMessage()` surfaced via a `Retry` action on the error banner (without appending duplicate user bubbles).
3. **Shared Logical Request Idempotency Key (`ai_repository.dart`, `ai_assistant_provider.dart`):**
   - Both `AIRepository.streamChat()` and `AIRepository.sendChat()` now accept an explicit `idempotencyKey`.
   - `_executeSend` generates a single `requestId = IdempotencyUtils.newUuidV4()` per logical user submission and passes it to both SSE streaming and non-streaming `/ai/chat` fallback.
4. **Clean SSE EOF Flush (`api_client.dart`):**
   - Updated `postSseStream()` to process any trailing `leftover` line and flush non-empty `dataBuffer` at stream EOF, and preserve multi-line `data:` lines cleanly with `\n`.
5. **Conversation Isolation Guards (`ai_assistant_provider.dart`):**
   - `isStillActive()` verifies `mounted && !cancelToken.isCancelled && _activeRequestId == requestId` before mutating state on any SSE or fallback event.
   - `selectConversation()` and `clearConversation()` clear `_activeRequestId` and cancel active tokens before updating conversation state.

---

## 4. Verification Summary

- **Flutter Tests (`test/audit_regression_test.dart`):**
  - Verified placeholder `ast_...` is replaced in-place by backend UUID `message_id` resulting in strictly `1` user bubble and `1` assistant bubble (`57/57` full suite passing).
  - Verified duplicate concurrent `sendMessage()` submissions are blocked (`streamCalls == 1`) and fallback `/ai/chat` shares the identical `Idempotency-Key`.
  - Verified `ApiClient.postSseStream()` flushes final `done` events at EOF without a trailing blank line.
- **Backend API Tests (`tests/api/test_audit_regressions.py`):** See `docs/END_TO_END_TEST_REPORT.md` for execution scope and results.

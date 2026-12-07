# Flutter Integration Guide — AI Assistant (Milestone 6)

This guide defines the REST, Server-Sent Events (SSE), Conversation, and Approval contracts for `SpendHunt AI` (`AIAssistantScreen` / `AIAssistantNotifier`).

## 1. Authentication & Security Headers

- Send `Authorization: Bearer <access_token>` on every `/api/v1/ai/*` request.
- Store JWT access & refresh tokens in platform secure storage (`flutter_secure_storage`), never in `SharedPreferences` or logs.
- Optional `Idempotency-Key: <uuid-v4>` on `POST /api/v1/ai/chat` prevents duplicate assistant replies on mobile network retries.

---

## 2. Chat & SSE Streaming API

### Synchronous Chat: `POST /api/v1/ai/chat`
Request:
```json
{
  "message": "How much did I spend on food last month?",
  "conversation_id": null,
  "currency": "INR"
}
```
Response (`200 OK`):
```json
{
  "success": true,
  "data": {
    "conversation_id": "uuid",
    "message_id": "uuid",
    "response": "Your total posted expenses...",
    "intent": "expense_analysis",
    "agent": "expense_agent",
    "confidence": 0.9,
    "data": {
      "period": "monthly",
      "currency": "INR",
      "current_total": "12500.00",
      "previous_total": "11160.00",
      "change_percent": "12.01"
    },
    "citations": ["analytics.spending"],
    "suggestions": ["View category breakdown"],
    "requires_approval": false,
    "proposed_action": null,
    "execution_status": "completed",
    "created_at": "2026-12-05T15:30:00Z"
  }
}
```
All monetary amounts inside `data` are serialized as fixed-scale decimal strings (`"12500.00"`).

### Streaming Chat (SSE): `POST /api/v1/ai/chat/stream`
Returns `text/event-stream` with structured events (never raw provider frames):
1. `event: metadata` -> `{"status": "started", "conversation_id": "..."}`
2. `event: agent_routed` -> `{"conversation_id": "...", "message_id": "...", "intent": "...", "agent": "...", "confidence": 0.9}`
3. `event: delta` -> `{"content": "chunk of text "}`
4. `event: done` -> complete `AIChatResponse` JSON payload
5. `event: error` -> `{"code": "...", "message": "Unable to complete AI response safely."}`

---

## 3. Conversations & Messages (`/api/v1/ai/conversations`)

- `GET /api/v1/ai/conversations?status=active&page=1&page_size=20`
- `POST /api/v1/ai/conversations` (`{"title": "Budget Review"}`)
- `GET /api/v1/ai/conversations/{conversation_id}`
- `PATCH /api/v1/ai/conversations/{conversation_id}` (`{"title": "...", "status": "archived"}`)
- `DELETE /api/v1/ai/conversations/{conversation_id}`
- `GET /api/v1/ai/conversations/{conversation_id}/messages?page=1&page_size=50`

---

## 4. Human-in-the-Loop Action Approvals

When `requires_approval == true`, display `proposed_action` (`id`, `action_type`, `title`, `description`, `payload_json`) with **Approve** / **Reject** buttons:
- `POST /api/v1/ai/actions/{action_id}/approve` (optional `{"reason": "Confirmed"}`) -> executes via authoritative domain service and logs audit entry.
- `POST /api/v1/ai/actions/{action_id}/reject` -> marks rejected without altering accounts/budgets/goals.

---

## 5. Example Dart Model

```dart
class AIChatReply {
  final String conversationId;
  final String messageId;
  final String response;
  final String intent;
  final String agent;
  final double confidence;
  final Map<String, dynamic>? data;
  final List<String> suggestions;
  final bool requiresApproval;
  final Map<String, dynamic>? proposedAction;

  AIChatReply({
    required this.conversationId,
    required this.messageId,
    required this.response,
    required this.intent,
    required this.agent,
    required this.confidence,
    this.data,
    this.suggestions = const [],
    this.requiresApproval = false,
    this.proposedAction,
  });

  factory AIChatReply.fromJson(Map<String, dynamic> json) => AIChatReply(
        conversationId: json['conversation_id'] as String,
        messageId: json['message_id'] as String,
        response: json['response'] as String,
        intent: json['intent'] as String,
        agent: json['agent'] as String,
        confidence: (json['confidence'] as num).toDouble(),
        data: json['data'] as Map<String, dynamic>?,
        suggestions: List<String>.from(json['suggestions'] ?? const []),
        requiresApproval: json['requires_approval'] as bool? ?? false,
        proposedAction: json['proposed_action'] as Map<String, dynamic>?,
      );
}
```

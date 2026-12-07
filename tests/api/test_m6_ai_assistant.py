"""API tests for AI chat, SSE streaming, conversations CRUD, approvals, and Celery tasks."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from langchain_core.language_models.chat_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.ai.base import LLMProvider
from app.core.ai.exceptions import AIQuotaExceededError
from app.core.ai.schemas import LLMCompletionResult, LLMMessage, LLMUsage
from app.modules.ai.router import get_ai_llm_provider
from app.workers.tasks.ai_tasks import (
    generate_conversation_title_for_user,
    generate_user_insights_background,
)


class _MockLLMProvider(LLMProvider):
    provider_name = "mock_gemini"
    model_name = "gemini-2.5-flash"

    def __init__(self, *, fail_quota: bool = False) -> None:
        self._fail_quota = fail_quota

    @property
    def is_configured(self) -> bool:
        return True

    def as_chat_model(self) -> BaseChatModel | None:
        return None

    async def generate(
        self,
        *,
        messages: list[LLMMessage],
        temperature: float = 0.2,
    ) -> LLMCompletionResult:
        _ = (messages, temperature)
        if self._fail_quota:
            raise AIQuotaExceededError("Simulated Gemini quota exceeded.")
        return LLMCompletionResult(
            text="Mock grounded financial insight based strictly on verified backend metrics.",
            model=self.model_name,
            provider=self.provider_name,
            usage=LLMUsage(prompt_tokens=42, completion_tokens=18, total_tokens=60, latency_ms=15),
        )

    async def astream_tokens(
        self,
        *,
        messages: list[LLMMessage],
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        _ = (messages, temperature)
        for token in ["Mock ", "streamed ", "answer."]:
            yield token


async def _register(client: AsyncClient, email: str) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "AI Tester"},
    )
    assert reg.status_code == 201
    data = reg.json()["data"]
    return {"Authorization": f"Bearer {data['tokens']['access_token']}"}, data["user"]["id"]


async def test_ai_chat_streaming_conversations_and_approval_workflows(
    client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    headers, user_id_str = await _register(client, "ai_api@finpilot.ai")
    now = datetime.now(UTC)

    # Override AI provider dependency cleanly via FastAPI app attached to ASGITransport
    fastapi_app = client._transport.app  # type: ignore[attr-defined]
    fastapi_app.dependency_overrides[get_ai_llm_provider] = lambda: _MockLLMProvider()

    try:
        # Seed user account, food expense, and investment
        acct = (
            await client.post(
                "/api/v1/accounts",
                json={"name": "Bank", "account_type": "savings", "opening_balance": "50000.00"},
                headers=headers,
            )
        ).json()["data"]
        await client.post(
            "/api/v1/transactions",
            json={
                "account_id": acct["id"],
                "transaction_type": "expense",
                "amount": "3200.00",
                "description": "Swiggy Food Delivery",
                "merchant": "Swiggy",
                "transaction_date": now.isoformat(),
            },
            headers=headers,
        )

        # 1. Synchronous chat -> expense_agent + idempotent replay
        c_headers = {**headers, "Idempotency-Key": "ai-chat-1"}
        r1 = await client.post(
            "/api/v1/ai/chat",
            json={"message": "How much did I spend on food this month?", "currency": "INR"},
            headers=c_headers,
        )
        assert r1.status_code == 200
        d1 = r1.json()["data"]
        assert d1["agent"] == "expense_agent"
        assert d1["intent"] == "expense_analysis"
        assert d1["data"]["current_total"] == "3200.00"
        conv_id = d1["conversation_id"]

        replay = await client.post(
            "/api/v1/ai/chat",
            json={
                "message": "How much did I spend on food this month?",
                "conversation_id": conv_id,
                "currency": "INR",
            },
            headers=c_headers,
        )
        assert replay.status_code == 200
        assert replay.json()["data"]["message_id"] == d1["message_id"]

        # 2. Financial Health & Investment routing + required disclaimers
        r_health = await client.post(
            "/api/v1/ai/chat",
            json={"message": "How is my financial health score?", "conversation_id": conv_id},
            headers=headers,
        )
        assert r_health.status_code == 200
        assert r_health.json()["data"]["agent"] == "health_agent"
        assert "not a credit score" in r_health.json()["data"]["response"].lower()

        # 3. SSE Streaming chat endpoint
        stream_resp = await client.post(
            "/api/v1/ai/chat/stream",
            json={"message": "Predict my monthly expenses", "conversation_id": conv_id},
            headers=headers,
        )
        assert stream_resp.status_code == 200
        assert stream_resp.headers["content-type"].startswith("text/event-stream")
        body_text = stream_resp.text
        assert "event: metadata" in body_text
        assert "event: agent_routed" in body_text
        assert "event: delta" in body_text
        assert "event: done" in body_text

        # 4. Graceful degradation when upstream Gemini raises quota exceeded
        fastapi_app.dependency_overrides[get_ai_llm_provider] = lambda: _MockLLMProvider(
            fail_quota=True
        )
        degraded = await client.post(
            "/api/v1/ai/chat",
            json={"message": "Analyze my investment portfolio", "conversation_id": conv_id},
            headers=headers,
        )
        assert degraded.status_code == 200
        assert degraded.json()["data"]["execution_status"] == "provider_unavailable_fallback"
        assert "market risk" in degraded.json()["data"]["response"].lower()
        fastapi_app.dependency_overrides[get_ai_llm_provider] = lambda: _MockLLMProvider()

        # 5. Human-in-the-loop Approval & Rejection workflow
        prop_budget = await client.post(
            "/api/v1/ai/chat",
            json={"message": "Create a monthly budget of 15000", "currency": "INR"},
            headers=headers,
        )
        assert prop_budget.status_code == 200
        pd1 = prop_budget.json()["data"]
        assert pd1["requires_approval"] is True
        action_id = pd1["proposed_action"]["id"]

        # Must NOT have created budget yet before approval
        budgets_before = (await client.get("/api/v1/budgets", headers=headers)).json()["data"]
        assert len(budgets_before) == 0

        # Explicit approval executes domain mutation
        app_resp = await client.post(
            f"/api/v1/ai/actions/{action_id}/approve",
            json={"reason": "Confirmed budget"},
            headers=headers,
        )
        assert app_resp.status_code == 200
        assert app_resp.json()["data"]["status"] == "executed"
        budgets_after = (await client.get("/api/v1/budgets", headers=headers)).json()["data"]
        assert len(budgets_after) == 1
        assert budgets_after[0]["total_amount"] == "15000.00"

        # Second approval attempt -> 409 Conflict
        dup_app = await client.post(f"/api/v1/ai/actions/{action_id}/approve", headers=headers)
        assert dup_app.status_code == 409

        # Rejection workflow on savings goal proposal
        prop_goal = await client.post(
            "/api/v1/ai/chat",
            json={"message": "Create a savings goal of 50000", "currency": "INR"},
            headers=headers,
        )
        goal_action_id = prop_goal.json()["data"]["proposed_action"]["id"]
        rej_resp = await client.post(
            f"/api/v1/ai/actions/{goal_action_id}/reject",
            json={"reason": "Not now"},
            headers=headers,
        )
        assert rej_resp.status_code == 200
        assert rej_resp.json()["data"]["status"] == "rejected"
        assert (await client.get("/api/v1/savings/goals", headers=headers)).json()["data"] == []

        # 6. Conversation CRUD & Celery background helpers
        conv_create = await client.post(
            "/api/v1/ai/conversations",
            json={"title": "Q4 Review"},
            headers=headers,
        )
        assert conv_create.status_code == 201
        c2_id = conv_create.json()["data"]["id"]

        convs_list = await client.get("/api/v1/ai/conversations", headers=headers)
        assert convs_list.status_code == 200
        assert convs_list.json()["meta"]["total_items"] >= 2

        msgs_page = await client.get(
            f"/api/v1/ai/conversations/{conv_id}/messages?page=1&page_size=20",
            headers=headers,
        )
        assert msgs_page.status_code == 200
        assert msgs_page.json()["meta"]["total_items"] >= 4

        renamed = await client.patch(
            f"/api/v1/ai/conversations/{c2_id}",
            json={"title": "Renamed Q4 Review", "status": "archived"},
            headers=headers,
        )
        assert renamed.status_code == 200
        assert renamed.json()["data"]["status"] == "archived"

        from uuid import UUID

        async with db_session_factory() as session:
            title = await generate_conversation_title_for_user(
                session, conversation_id=UUID(conv_id), user_id=UUID(user_id_str)
            )
            assert title is not None
            await generate_user_insights_background(session, user_id=UUID(user_id_str))

        del_conv = await client.delete(f"/api/v1/ai/conversations/{c2_id}", headers=headers)
        assert del_conv.status_code == 200
        assert (
            await client.get(f"/api/v1/ai/conversations/{c2_id}", headers=headers)
        ).status_code == 404
    finally:
        fastapi_app.dependency_overrides.pop(get_ai_llm_provider, None)
        _ = timedelta

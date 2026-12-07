"""End-to-end API tests for M8 Recommendations, Simulations, Action Plans & LangGraph."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient


async def _register_and_seed_user(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword!2026", "full_name": "M8 Tester"},
    )
    assert reg.status_code == 201
    token = reg.json()["data"]["tokens"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    acct = (
        await client.post(
            "/api/v1/accounts",
            json={
                "name": "Salary Account",
                "account_type": "savings",
                "currency": "INR",
                "opening_balance": "30000.00",
            },
            headers=headers,
        )
    ).json()["data"]

    now = datetime.now(UTC)
    await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct["id"],
            "transaction_type": "income",
            "amount": "90000.00",
            "description": "Salary Credit",
            "transaction_date": (now - timedelta(days=3)).isoformat(),
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct["id"],
            "transaction_type": "expense",
            "amount": "45000.00",
            "description": "Monthly Expenses",
            "merchant": "Various",
            "transaction_date": (now - timedelta(days=1)).isoformat(),
        },
        headers=headers,
    )
    return headers


@pytest.mark.asyncio
async def test_m8_recommendations_feedback_preferences_and_action_plans_lifecycle(
    client: AsyncClient,
) -> None:
    headers = await _register_and_seed_user(client, "m8_api_lifecycle@finpilot.ai")

    # 1. Generate recommendations
    gen = await client.post(
        "/api/v1/recommendations/generate",
        json={"currency": "INR"},
        headers=headers,
    )
    assert gen.status_code == 200
    recs = gen.json()["data"]
    assert len(recs) >= 1
    first_id = recs[0]["id"]

    # 2. Overview & Active & History & Detail (detail marks viewed)
    ov = await client.get("/api/v1/recommendations/overview?currency=INR", headers=headers)
    assert ov.status_code == 200
    assert ov.json()["data"]["active_count"] >= 1

    active = await client.get("/api/v1/recommendations/active", headers=headers)
    assert active.status_code == 200 and len(active.json()["data"]) >= 1

    detail = await client.get(f"/api/v1/recommendations/{first_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["status"] == "viewed"

    # 3. Accept -> generates trackable Action Plan automatically
    acc = await client.post(
        f"/api/v1/recommendations/{first_id}/accept",
        json={"create_action_plan": True, "target_period": "monthly"},
        headers=headers,
    )
    assert acc.status_code == 200
    assert acc.json()["data"]["recommendation"]["status"] == "accepted"
    plan = acc.json()["data"]["action_plan"]
    assert plan is not None
    plan_id = plan["id"]
    assert Decimal(plan["progress_percentage"]) == Decimal("0.00")

    # 4. Complete action items and verify progress percentage hits 100.00
    items = plan["items"]
    assert len(items) >= 2
    for idx, item in enumerate(items):
        upd = await client.patch(
            f"/api/v1/action-plans/{plan_id}/items/{item['id']}",
            json={"status": "completed"},
            headers=headers,
        )
        assert upd.status_code == 200
        if idx == len(items) - 1:
            assert Decimal(upd.json()["data"]["progress_percentage"]) == Decimal("100.00")
            assert upd.json()["data"]["status"] == "completed"

    # 5. Add + delete custom action item & update plan metadata
    add_item = await client.post(
        f"/api/v1/action-plans/{plan_id}/items",
        json={"title": "Verify quarterly target", "description": "Check liquidity"},
        headers=headers,
    )
    assert add_item.status_code == 201
    new_item_id = add_item.json()["data"]["items"][-1]["id"]
    del_item = await client.delete(
        f"/api/v1/action-plans/{plan_id}/items/{new_item_id}", headers=headers
    )
    assert del_item.status_code == 200
    assert Decimal(del_item.json()["data"]["progress_percentage"]) == Decimal("100.00")

    # 6. Dismiss second recommendation if present & submit feedback + preferences
    if len(recs) >= 2:
        sec_id = recs[1]["id"]
        fb = await client.post(
            f"/api/v1/recommendations/{sec_id}/feedback",
            json={"feedback_type": "helpful", "reason": "Clear savings target"},
            headers=headers,
        )
        assert fb.status_code == 200
        dis = await client.post(
            f"/api/v1/recommendations/{sec_id}/dismiss",
            json={"status": "dismissed", "reason": "Already handled externally"},
            headers=headers,
        )
        assert dis.status_code == 200 and dis.json()["data"]["status"] == "dismissed"

    hist = await client.get("/api/v1/recommendations/history", headers=headers)
    assert hist.status_code == 200 and hist.json()["meta"]["total_items"] >= 1

    prefs_get = await client.get("/api/v1/recommendations/preferences", headers=headers)
    assert prefs_get.status_code == 200
    prefs_patch = await client.patch(
        "/api/v1/recommendations/preferences",
        json={
            "emergency_fund_target_months": 9,
            "preferred_explanation_style": "action_first",
            "disabled_categories": ["subscription_optimization"],
        },
        headers=headers,
    )
    assert prefs_patch.status_code == 200
    assert prefs_patch.json()["data"]["emergency_fund_target_months"] == 9


@pytest.mark.asyncio
async def test_m8_what_if_simulations_and_langgraph_advisory_routing(
    client: AsyncClient,
) -> None:
    headers = await _register_and_seed_user(client, "m8_api_sim@finpilot.ai")

    # Simulation CRUD lifecycle
    sim_create = await client.post(
        "/api/v1/financial-simulations",
        json={
            "scenario_name": "20% Salary Reduction Stress Test",
            "scenario_type": "income_decrease",
            "currency": "INR",
            "months_ahead": 6,
            "amount_delta": "20000.00",
        },
        headers=headers,
    )
    assert sim_create.status_code == 201
    scen = sim_create.json()["data"]
    scen_id = scen["id"]
    assert scen["calculated_results"]["monthly_cashflow_impact"] == "-20000.00"

    sim_list = await client.get("/api/v1/financial-simulations", headers=headers)
    assert sim_list.status_code == 200 and sim_list.json()["meta"]["total_items"] == 1

    sim_get = await client.get(f"/api/v1/financial-simulations/{scen_id}", headers=headers)
    assert sim_get.status_code == 200

    # LangGraph AI chat routing to financial_advisor_agent & scenario_simulation_agent
    chat_adv = await client.post(
        "/api/v1/ai/chat",
        json={
            "message": "Which financial action should I prioritize this week?",
            "currency": "INR",
        },
        headers=headers,
    )
    assert chat_adv.status_code == 200
    assert chat_adv.json()["data"]["agent"] == "financial_advisor_agent"

    chat_sim = await client.post(
        "/api/v1/ai/chat",
        json={
            "message": "What happens if my income decreases by 15000?",
            "currency": "INR",
        },
        headers=headers,
    )
    assert chat_sim.status_code == 200
    assert chat_sim.json()["data"]["agent"] == "scenario_simulation_agent"
    assert chat_sim.json()["data"]["requires_approval"] is False

    sim_del = await client.delete(f"/api/v1/financial-simulations/{scen_id}", headers=headers)
    assert sim_del.status_code == 200

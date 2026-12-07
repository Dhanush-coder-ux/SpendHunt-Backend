"""Cross-tenant isolation, validation, and AI non-mutation security tests for M8."""

from decimal import Decimal

import pytest
from httpx import AsyncClient


async def _register_and_fund(client: AsyncClient, email: str) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword!2026", "full_name": "Sec Tester"},
    )
    assert reg.status_code == 201
    token = reg.json()["data"]["tokens"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    acct = (
        await client.post(
            "/api/v1/accounts",
            json={
                "name": "Checking",
                "account_type": "current",
                "currency": "INR",
                "opening_balance": "50000.00",
            },
            headers=headers,
        )
    ).json()["data"]
    await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct["id"],
            "transaction_type": "income",
            "amount": "60000.00",
            "description": "Salary",
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct["id"],
            "transaction_type": "expense",
            "amount": "20000.00",
            "description": "Rent",
        },
        headers=headers,
    )
    return headers, acct["id"]


@pytest.mark.asyncio
async def test_cross_user_isolation_across_recommendations_simulations_and_plans(
    client: AsyncClient,
) -> None:
    alice, alice_acct_id = await _register_and_fund(client, "alice_m8@finpilot.ai")
    bob, _ = await _register_and_fund(client, "bob_m8@finpilot.ai")

    gen = await client.post(
        "/api/v1/recommendations/generate",
        json={"currency": "INR"},
        headers=alice,
    )
    assert gen.status_code == 200 and gen.json()["data"]
    rec_id = gen.json()["data"][0]["id"]

    sim = await client.post(
        "/api/v1/financial-simulations",
        json={
            "scenario_name": "Alice Secret Scenario",
            "scenario_type": "expense_decrease",
            "amount_delta": "5000.00",
        },
        headers=alice,
    )
    assert sim.status_code == 201
    scen_id = sim.json()["data"]["id"]

    plan = await client.post(
        "/api/v1/action-plans",
        json={
            "title": "Alice Emergency Reserve",
            "items": [{"title": "Step 1", "description": "Track expenses"}],
        },
        headers=alice,
    )
    assert plan.status_code == 201
    plan_id = plan.json()["data"]["id"]
    item_id = plan.json()["data"]["items"][0]["id"]

    # Bob must get 404 for every single Alice resource
    assert (await client.get(f"/api/v1/recommendations/{rec_id}", headers=bob)).status_code == 404
    assert (
        await client.post(
            f"/api/v1/recommendations/{rec_id}/feedback",
            json={"feedback_type": "helpful"},
            headers=bob,
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/recommendations/{rec_id}/accept",
            json={"create_action_plan": True},
            headers=bob,
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/recommendations/{rec_id}/dismiss",
            json={"status": "dismissed"},
            headers=bob,
        )
    ).status_code == 404

    assert (
        await client.get(f"/api/v1/financial-simulations/{scen_id}", headers=bob)
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/financial-simulations/{scen_id}", headers=bob)
    ).status_code == 404

    assert (await client.get(f"/api/v1/action-plans/{plan_id}", headers=bob)).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/action-plans/{plan_id}",
            json={"title": "Hijacked"},
            headers=bob,
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/action-plans/{plan_id}/items/{item_id}",
            json={"status": "completed"},
            headers=bob,
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/action-plans/{plan_id}/items/{item_id}",
            headers=bob,
        )
    ).status_code == 404

    # AI Simulation & Advisor chats must never mutate Alice's real ledger balance
    bal_before = Decimal(
        (await client.get(f"/api/v1/accounts/{alice_acct_id}/balance", headers=alice)).json()[
            "data"
        ]["current_balance"]
    )
    await client.post(
        "/api/v1/ai/chat",
        json={"message": "Can I afford a 250000 major purchase?", "currency": "INR"},
        headers=alice,
    )
    bal_after = Decimal(
        (await client.get(f"/api/v1/accounts/{alice_acct_id}/balance", headers=alice)).json()[
            "data"
        ]["current_balance"]
    )
    assert bal_before == bal_after == Decimal("90000.00")


@pytest.mark.asyncio
async def test_m8_input_validation_guards(client: AsyncClient) -> None:
    alice, _ = await _register_and_fund(client, "m8_val@finpilot.ai")

    bad_purchase = await client.post(
        "/api/v1/financial-simulations",
        json={
            "scenario_name": "Missing Price",
            "scenario_type": "major_purchase_affordability",
        },
        headers=alice,
    )
    assert bad_purchase.status_code == 422

    bad_ef_months = await client.patch(
        "/api/v1/recommendations/preferences",
        json={"emergency_fund_target_months": 5},
        headers=alice,
    )
    assert bad_ef_months.status_code == 422

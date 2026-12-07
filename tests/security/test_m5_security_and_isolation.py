"""Cross-tenant isolation and authentication enforcement tests for Milestone 5."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Sec M5"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_m5_unauthenticated_and_cross_user_isolation(client: AsyncClient) -> None:
    # Unauthenticated requests rejected with 401
    for url in [
        "/api/v1/analytics/net-worth",
        "/api/v1/analytics/net-worth/history",
        "/api/v1/analytics/net-worth/breakdown",
        "/api/v1/analytics/spending",
        "/api/v1/analytics/spending/trends",
        "/api/v1/analytics/spending/categories",
        "/api/v1/analytics/spending/merchants",
        "/api/v1/analytics/spending/anomalies",
        "/api/v1/analytics/cashflow/history",
        "/api/v1/analytics/cashflow/upcoming",
        "/api/v1/analytics/financial-health",
        "/api/v1/analytics/financial-health/history",
        "/api/v1/analytics/forecast",
        "/api/v1/analytics/forecast/expenses",
        "/api/v1/analytics/forecast/savings",
        "/api/v1/insights",
        "/api/v1/reports",
    ]:
        assert (await client.get(url)).status_code == 401

    alice = await _register(client, "alice_m5@finpilot.ai")
    bob = await _register(client, "bob_m5@finpilot.ai")
    now = datetime.now(UTC)

    # Alice builds private balances, recurring subscription & report
    acct = (
        await client.post(
            "/api/v1/accounts",
            json={
                "name": "Alice Private",
                "account_type": "savings",
                "opening_balance": "90000.00",
            },
            headers=alice,
        )
    ).json()["data"]
    await client.post(
        "/api/v1/subscriptions",
        json={
            "name": "Alice Secret SaaS",
            "amount": "2000.00",
            "billing_cycle": "monthly",
            "start_date": (now - timedelta(days=5)).isoformat(),
            "next_billing_date": (now + timedelta(days=10)).isoformat(),
        },
        headers=alice,
    )
    await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct["id"],
            "transaction_type": "expense",
            "amount": "1500.00",
            "description": "Alice Grocery",
            "transaction_date": now.isoformat(),
        },
        headers=alice,
    )

    alice_insights = (await client.get("/api/v1/insights", headers=alice)).json()["data"]
    assert len(alice_insights) >= 1
    alice_ins_id = alice_insights[0]["id"]

    alice_rep = (
        await client.post(
            "/api/v1/reports",
            json={"report_type": "weekly", "export_format": "pdf", "currency": "INR"},
            headers=alice,
        )
    ).json()["data"]
    alice_rep_id = alice_rep["id"]

    # Bob has zero net worth and zero analytics leakage from Alice
    bob_nw = (await client.get("/api/v1/analytics/net-worth", headers=bob)).json()["data"]
    assert bob_nw["net_worth"] == "0.00"
    bob_ins = (await client.get("/api/v1/insights", headers=bob)).json()["data"]
    assert bob_ins == []

    # Bob cannot view, mark read, or download Alice's insight or report -> 404
    assert (await client.get(f"/api/v1/insights/{alice_ins_id}", headers=bob)).status_code == 404
    assert (
        await client.patch(f"/api/v1/insights/{alice_ins_id}/read", headers=bob)
    ).status_code == 404
    assert (await client.get(f"/api/v1/reports/{alice_rep_id}", headers=bob)).status_code == 404
    assert (
        await client.get(f"/api/v1/reports/{alice_rep_id}/download", headers=bob)
    ).status_code == 404

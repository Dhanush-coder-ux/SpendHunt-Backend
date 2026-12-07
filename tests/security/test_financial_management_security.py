"""Cross-tenant IDOR & reference isolation security tests for Milestone 4."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Sec Tester"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_cross_tenant_isolation_across_milestone4(client: AsyncClient) -> None:
    alice = await _register(client, "alice_m4@finpilot.ai")
    bob = await _register(client, "bob_m4@finpilot.ai")
    now = datetime.now(UTC)

    alice_acct = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Alice Bank", "account_type": "savings", "opening_balance": "10000.00"},
            headers=alice,
        )
    ).json()["data"]
    alice_budget = (
        await client.post(
            "/api/v1/budgets",
            json={
                "name": "Alice Budget",
                "total_amount": "5000.00",
                "start_date": now.isoformat(),
                "end_date": (now + timedelta(days=30)).isoformat(),
            },
            headers=alice,
        )
    ).json()["data"]
    alice_goal = (
        await client.post(
            "/api/v1/savings/goals",
            json={
                "name": "Alice Goal",
                "target_amount": "20000.00",
                "target_date": (now + timedelta(days=90)).isoformat(),
            },
            headers=alice,
        )
    ).json()["data"]
    alice_inv = (
        await client.post(
            "/api/v1/investments",
            json={
                "name": "Alice ETF",
                "asset_type": "stocks",
                "quantity": "10",
                "average_purchase_price": "100.00",
                "purchase_date": now.isoformat(),
            },
            headers=alice,
        )
    ).json()["data"]
    alice_loan = (
        await client.post(
            "/api/v1/loans",
            json={
                "name": "Alice Loan",
                "loan_type": "personal",
                "principal_amount": "10000.00",
                "annual_interest_rate": "10.00",
                "tenure_months": 12,
                "start_date": now.isoformat(),
            },
            headers=alice,
        )
    ).json()["data"]
    alice_sub = (
        await client.post(
            "/api/v1/subscriptions",
            json={
                "name": "Alice Sub",
                "amount": "500.00",
                "billing_cycle": "monthly",
                "start_date": now.isoformat(),
                "next_billing_date": (now + timedelta(days=10)).isoformat(),
            },
            headers=alice,
        )
    ).json()["data"]

    # Bob cannot read, mutate, or delete any of Alice's Milestone 4 resources
    for method, url in [
        ("get", f"/api/v1/budgets/{alice_budget['id']}"),
        ("delete", f"/api/v1/budgets/{alice_budget['id']}"),
        ("get", f"/api/v1/savings/goals/{alice_goal['id']}"),
        ("delete", f"/api/v1/savings/goals/{alice_goal['id']}"),
        ("get", f"/api/v1/investments/{alice_inv['id']}"),
        ("delete", f"/api/v1/investments/{alice_inv['id']}"),
        ("get", f"/api/v1/loans/{alice_loan['id']}"),
        ("get", f"/api/v1/loans/{alice_loan['id']}/schedule"),
        ("get", f"/api/v1/subscriptions/{alice_sub['id']}"),
        ("post", f"/api/v1/subscriptions/{alice_sub['id']}/pause"),
    ]:
        resp = await getattr(client, method)(url, headers=bob)
        assert resp.status_code == 404, (
            f"Expected 404 for Bob {method} {url}, got {resp.status_code}"
        )

    # Bob cannot link Alice's bank account to his subscription or savings transfer
    bad_sub = await client.post(
        "/api/v1/subscriptions",
        json={
            "name": "Hijack Sub",
            "amount": "100.00",
            "billing_cycle": "monthly",
            "start_date": now.isoformat(),
            "next_billing_date": (now + timedelta(days=5)).isoformat(),
            "account_id": alice_acct["id"],
        },
        headers=bob,
    )
    assert bad_sub.status_code == 422

    # All M4 endpoints reject unauthenticated access
    for url in [
        "/api/v1/budgets",
        "/api/v1/savings/goals",
        "/api/v1/investments",
        "/api/v1/loans",
        "/api/v1/subscriptions",
        "/api/v1/notifications",
    ]:
        assert (await client.get(url)).status_code == 401

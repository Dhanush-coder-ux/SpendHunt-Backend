"""API tests for Budget management, allocations, spending calculation, and overview."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Budget Tester"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_budgets_lifecycle_and_deduplicated_spending(client: AsyncClient) -> None:
    headers = await _register(client, "budgets@finpilot.ai")
    now = datetime.now(UTC)

    # Create bank account & categories
    acct = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Main Bank", "account_type": "savings", "opening_balance": "50000.00"},
            headers=headers,
        )
    ).json()["data"]
    food_cat = (
        await client.post(
            "/api/v1/categories",
            json={"name": "Dining Test", "category_type": "expense"},
            headers=headers,
        )
    ).json()["data"]

    # Invalid allocation sum > total_amount -> 422
    bad = await client.post(
        "/api/v1/budgets",
        json={
            "name": "Invalid Budget",
            "total_amount": "5000.00",
            "currency": "INR",
            "budget_type": "monthly",
            "start_date": (now - timedelta(days=5)).isoformat(),
            "end_date": (now + timedelta(days=25)).isoformat(),
            "categories": [{"category_id": food_cat["id"], "allocated_amount": "6000.00"}],
        },
        headers=headers,
    )
    assert bad.status_code == 422

    # Create two overlapping budgets matching Dining Test expense
    b1 = (
        await client.post(
            "/api/v1/budgets",
            json={
                "name": "Monthly Dining",
                "total_amount": "5000.00",
                "currency": "INR",
                "budget_type": "monthly",
                "start_date": (now - timedelta(days=5)).isoformat(),
                "end_date": (now + timedelta(days=25)).isoformat(),
                "alert_threshold": "0.80",
                "categories": [{"category_id": food_cat["id"], "allocated_amount": "4500.00"}],
            },
            headers=headers,
        )
    ).json()["data"]
    b2 = (
        await client.post(
            "/api/v1/budgets",
            json={
                "name": "Overall Spending",
                "total_amount": "10000.00",
                "currency": "INR",
                "budget_type": "monthly",
                "start_date": (now - timedelta(days=5)).isoformat(),
                "end_date": (now + timedelta(days=25)).isoformat(),
                "alert_threshold": "0.80",
            },
            headers=headers,
        )
    ).json()["data"]

    # Record two posted expenses (reverse the second) and an income tx
    created_tx_ids: list[str] = []
    for tx_payload in [
        {
            "account_id": acct["id"],
            "transaction_type": "expense",
            "amount": "4200.00",
            "currency": "INR",
            "description": "Dinner",
            "category_id": food_cat["id"],
            "transaction_date": now.isoformat(),
        },
        {
            "account_id": acct["id"],
            "transaction_type": "expense",
            "amount": "900.00",
            "currency": "INR",
            "description": "Reversed Lunch",
            "category_id": food_cat["id"],
            "transaction_date": now.isoformat(),
        },
        {
            "account_id": acct["id"],
            "transaction_type": "income",
            "amount": "10000.00",
            "currency": "INR",
            "description": "Bonus",
            "transaction_date": now.isoformat(),
        },
    ]:
        resp = await client.post("/api/v1/transactions", json=tx_payload, headers=headers)
        assert resp.status_code == 201
        created_tx_ids.append(resp.json()["data"]["id"])

    rev_resp = await client.delete(f"/api/v1/transactions/{created_tx_ids[1]}", headers=headers)
    assert rev_resp.status_code == 200
    assert rev_resp.json()["data"]["status"] == "reversed"

    # Verify b1 computed spent = 4200.00 (ignores pending & income) & threshold breached (>= 80%)
    detail = (await client.get(f"/api/v1/budgets/{b1['id']}", headers=headers)).json()["data"]
    assert detail["spent_amount"] == "4200.00"
    assert detail["remaining_amount"] == "800.00"
    assert detail["is_threshold_breached"] is True
    assert detail["is_exceeded"] is False

    # Overview deduplicates the 4200.00 transaction across both overlapping budgets!
    overview = (await client.get("/api/v1/budgets/overview?currency=INR", headers=headers)).json()[
        "data"
    ]
    assert overview["active_budgets_count"] == 2
    assert overview["deduplicated_total_spent"] == "4200.00"

    # Analytics & matching transactions endpoints
    analytics = await client.get(f"/api/v1/budgets/{b1['id']}/analytics", headers=headers)
    assert analytics.status_code == 200
    assert analytics.json()["data"]["budget"]["id"] == b1["id"]

    txs = await client.get(f"/api/v1/budgets/{b1['id']}/transactions", headers=headers)
    assert txs.status_code == 200
    assert len(txs.json()["data"]) == 1

    # Update allocation and delete second budget
    alloc_id = b1["category_allocations"][0]["id"]
    upd_alloc = await client.patch(
        f"/api/v1/budgets/{b1['id']}/categories/{alloc_id}",
        json={"allocated_amount": "5000.00"},
        headers=headers,
    )
    assert upd_alloc.status_code == 200
    assert (await client.delete(f"/api/v1/budgets/{b2['id']}", headers=headers)).status_code == 200

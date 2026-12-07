"""API tests for Categories, Transactions, Reversals, Filtering, and Analytics Summaries."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


async def _setup_account(client: AsyncClient, email: str) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPass123", "full_name": "Tx Tester"},
    )
    token = reg.json()["data"]["tokens"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    acct = await client.post(
        "/api/v1/accounts",
        json={"name": "Main Bank", "account_type": "savings", "opening_balance": "10000.00"},
        headers=headers,
    )
    return headers, acct.json()["data"]["id"]


async def test_category_management_and_system_immutability(client: AsyncClient) -> None:
    """Default Indian categories are seeded and immutable; custom categories support CRUD."""
    headers, _ = await _setup_account(client, "cats@finpilot.ai")

    cats_resp = await client.get("/api/v1/categories", headers=headers)
    assert cats_resp.status_code == 200
    cats = cats_resp.json()["data"]
    assert len(cats) >= 18
    food_cat = next(c for c in cats if c["name"] == "Food" and c["category_type"] == "expense")
    assert food_cat["is_system"] is True

    # Cannot modify or delete system category
    patch_sys = await client.patch(
        f"/api/v1/categories/{food_cat['id']}",
        json={"name": "Hacked Food"},
        headers=headers,
    )
    assert patch_sys.status_code == 403

    del_sys = await client.delete(f"/api/v1/categories/{food_cat['id']}", headers=headers)
    assert del_sys.status_code == 403

    # Custom category CRUD works
    custom_resp = await client.post(
        "/api/v1/categories",
        json={"name": "Pet Care", "category_type": "expense", "icon": "dog", "color": "#574A24"},
        headers=headers,
    )
    assert custom_resp.status_code == 201
    custom_id = custom_resp.json()["data"]["id"]

    upd = await client.patch(
        f"/api/v1/categories/{custom_id}",
        json={"name": "Pet Care & Vet"},
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["name"] == "Pet Care & Vet"

    del_ok = await client.delete(f"/api/v1/categories/{custom_id}", headers=headers)
    assert del_ok.status_code == 200


async def test_transactions_updates_reversals_filtering_and_analytics(
    client: AsyncClient,
) -> None:
    """Full lifecycle: income, expense, validation, edit, reversal, filters & summaries."""
    headers, acct_id = await _setup_account(client, "txflow@finpilot.ai")
    cats = (await client.get("/api/v1/transactions/categories", headers=headers)).json()["data"]
    food_id = next(c["id"] for c in cats if c["name"] == "Food")
    salary_id = next(c["id"] for c in cats if c["name"] == "Salary")

    # Category type mismatch rejected
    bad_cat = await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct_id,
            "transaction_type": "expense",
            "amount": "200.00",
            "description": "Dinner",
            "category_id": salary_id,
        },
        headers=headers,
    )
    assert bad_cat.status_code == 400
    assert bad_cat.json()["error"]["code"] == "category_type_mismatch"

    # Insufficient asset balance rejected
    overdraft = await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct_id,
            "transaction_type": "expense",
            "amount": "99000.00",
            "description": "Too expensive",
            "category_id": food_id,
        },
        headers=headers,
    )
    assert overdraft.status_code == 400
    assert overdraft.json()["error"]["code"] == "insufficient_balance"

    now = datetime.now(UTC)
    # Create Income: +50000 -> balance 60000
    inc = await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct_id,
            "transaction_type": "income",
            "amount": "50000.00",
            "description": "Monthly Salary",
            "merchant": "Acme Corp",
            "category_id": salary_id,
            "transaction_date": (now - timedelta(days=2)).isoformat(),
        },
        headers=headers,
    )
    assert inc.status_code == 201

    # Create Expense: -1500 -> balance 58500
    exp = await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct_id,
            "transaction_type": "expense",
            "amount": "1500.00",
            "description": "Swiggy Dinner",
            "merchant": "Swiggy",
            "category_id": food_id,
            "transaction_date": (now - timedelta(days=1)).isoformat(),
        },
        headers=headers,
    )
    assert exp.status_code == 201
    exp_id = exp.json()["data"]["id"]

    # Update Expense amount from 1500 to 2500 -> balance 57500 & reconciled!
    upd = await client.patch(
        f"/api/v1/transactions/{exp_id}",
        json={"amount": "2500.00", "notes": "Group dinner"},
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["amount"] == "2500.00"

    bal_after_upd = await client.get(f"/api/v1/accounts/{acct_id}/balance", headers=headers)
    assert bal_after_upd.json()["data"]["current_balance"] == "57500.00"
    assert bal_after_upd.json()["data"]["is_reconciled"] is True

    # Create a second expense to reverse later
    exp2 = await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct_id,
            "transaction_type": "expense",
            "amount": "500.00",
            "description": "Mistake charge",
            "category_id": food_id,
        },
        headers=headers,
    )
    exp2_id = exp2.json()["data"]["id"]

    rev = await client.delete(f"/api/v1/transactions/{exp2_id}", headers=headers)
    assert rev.status_code == 200
    assert rev.json()["data"]["status"] == "reversed"

    # Double reversal blocked
    rev_again = await client.delete(f"/api/v1/transactions/{exp2_id}", headers=headers)
    assert rev_again.status_code == 409

    # Filter by search + date range + category
    filtered = await client.get(
        "/api/v1/transactions",
        params={"search": "Swiggy", "category_id": food_id, "status": "posted"},
        headers=headers,
    )
    assert filtered.status_code == 200
    assert filtered.json()["meta"]["total_items"] == 1
    assert filtered.json()["data"][0]["description"] == "Swiggy Dinner"

    # Summary & Analytics exclude reversed transactions
    summary = (await client.get("/api/v1/transactions/summary", headers=headers)).json()["data"]
    assert summary["total_income"] == "50000.00"
    assert summary["total_expenses"] == "2500.00"
    assert summary["net_cash_flow"] == "47500.00"

    overview = (
        await client.get("/api/v1/analytics/overview?period=monthly", headers=headers)
    ).json()["data"]
    assert overview["total_income"] == "50000.00"
    assert overview["total_expenses"] == "2500.00"
    assert overview["total_cash_and_bank_balance"] == "57500.00"
    assert overview["net_available_balance"] == "57500.00"

    cat_break = (
        await client.get(
            "/api/v1/analytics/category-breakdown?transaction_type=expense&period=monthly",
            headers=headers,
        )
    ).json()["data"]
    assert cat_break["total_amount"] == "2500.00"
    assert cat_break["items"][0]["percentage"] == "100.00"

    acct_break = (
        await client.get("/api/v1/analytics/account-breakdown?period=monthly", headers=headers)
    ).json()["data"]
    assert acct_break["accounts"][0]["period_income"] == "50000.00"
    assert acct_break["accounts"][0]["period_expenses"] == "2500.00"

"""API tests for FinancialAccount CRUD, archiving, closure, and ledger reconciliation."""

from httpx import AsyncClient


async def _auth_headers(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPass123", "full_name": "Account Tester"},
    )
    assert reg.status_code == 201
    token = reg.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def test_create_update_archive_and_reconcile_accounts(client: AsyncClient) -> None:
    """Create savings & credit card accounts, replay idempotency, archive, and reconcile."""
    headers = await _auth_headers(client, "accounts@finpilot.ai")

    # Create savings account with idempotency key
    create_headers = {**headers, "Idempotency-Key": "acct-create-001"}
    payload = {
        "name": "HDFC Salary",
        "account_type": "savings",
        "currency": "INR",
        "opening_balance": "50000.00",
        "account_number_last_four": "4821",
        "institution": "HDFC Bank",
    }
    resp1 = await client.post("/api/v1/accounts", json=payload, headers=create_headers)
    assert resp1.status_code == 201
    acct = resp1.json()["data"]
    assert acct["current_balance"] == "50000.00"
    assert acct["is_liability"] is False

    # Replay same Idempotency-Key -> 200 and same ID
    replay = await client.post("/api/v1/accounts", json=payload, headers=create_headers)
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == acct["id"]

    # Create credit card with opening balance (treated as liability, NOT positive cash)
    cc_resp = await client.post(
        "/api/v1/accounts",
        json={
            "name": "Axis Magnus Card",
            "account_type": "credit_card",
            "currency": "INR",
            "opening_balance": "12000.00",
            "account_number_last_four": "5512",
        },
        headers=headers,
    )
    assert cc_resp.status_code == 201
    cc = cc_resp.json()["data"]
    assert cc["is_liability"] is True
    assert cc["current_balance"] == "-12000.00"
    assert cc["outstanding_liability"] == "12000.00"

    # Reconcile both accounts against double-entry ledger
    bal_sav = await client.get(f"/api/v1/accounts/{acct['id']}/balance", headers=headers)
    assert bal_sav.status_code == 200
    assert bal_sav.json()["data"]["is_reconciled"] is True
    assert bal_sav.json()["data"]["ledger_balance"] == "50000.00"

    bal_cc = await client.get(f"/api/v1/accounts/{cc['id']}/balance", headers=headers)
    assert bal_cc.status_code == 200
    assert bal_cc.json()["data"]["is_reconciled"] is True
    assert bal_cc.json()["data"]["outstanding_liability"] == "12000.00"

    # Non-zero balance cannot be closed or deleted
    close_fail = await client.patch(
        f"/api/v1/accounts/{acct['id']}",
        json={"status": "closed"},
        headers=headers,
    )
    assert close_fail.status_code == 400

    del_fail = await client.delete(f"/api/v1/accounts/{acct['id']}", headers=headers)
    assert del_fail.status_code == 409

    # Archiving works cleanly
    archive_resp = await client.patch(
        f"/api/v1/accounts/{acct['id']}",
        json={"name": "HDFC Old Salary", "status": "archived"},
        headers=headers,
    )
    assert archive_resp.status_code == 200
    assert archive_resp.json()["data"]["status"] == "archived"

    # Zero-balance unused account can be deleted cleanly
    zero_resp = await client.post(
        "/api/v1/accounts",
        json={"name": "Temp Cash", "account_type": "cash", "opening_balance": "0.00"},
        headers=headers,
    )
    zero_id = zero_resp.json()["data"]["id"]
    del_ok = await client.delete(f"/api/v1/accounts/{zero_id}", headers=headers)
    assert del_ok.status_code == 200

    listed = await client.get("/api/v1/accounts?page=1&page_size=10", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["meta"]["total_items"] == 2

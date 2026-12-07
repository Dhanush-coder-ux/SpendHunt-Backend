"""API tests for atomic inter-account transfers, idempotency, rollbacks, and cashflow."""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient


async def _register_and_two_accounts(
    client: AsyncClient, email: str
) -> tuple[dict[str, str], str, str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPass123", "full_name": "Transfer Tester"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}

    src = await client.post(
        "/api/v1/accounts",
        json={"name": "HDFC Savings", "account_type": "savings", "opening_balance": "10000.00"},
        headers=headers,
    )
    dst = await client.post(
        "/api/v1/accounts",
        json={
            "name": "Paytm Wallet",
            "account_type": "digital_wallet",
            "opening_balance": "500.00",
        },
        headers=headers,
    )
    cc = await client.post(
        "/api/v1/accounts",
        json={"name": "Axis Card", "account_type": "credit_card", "opening_balance": "4000.00"},
        headers=headers,
    )
    return headers, src.json()["data"]["id"], dst.json()["data"]["id"], cc.json()["data"]["id"]


async def test_atomic_transfer_idempotency_and_analytics_exclusion(client: AsyncClient) -> None:
    """Transfer moves funds atomically, replays idempotently, and stays out of P&L."""
    headers, src_id, dst_id, cc_id = await _register_and_two_accounts(
        client, "transfer@finpilot.ai"
    )

    tr_headers = {**headers, "Idempotency-Key": "tr-001"}
    payload = {
        "source_account_id": src_id,
        "destination_account_id": dst_id,
        "amount": "2500.00",
        "description": "Wallet top-up",
    }
    res1 = await client.post("/api/v1/transactions/transfer", json=payload, headers=tr_headers)
    assert res1.status_code == 201
    tr_id = res1.json()["data"]["transfer_id"]

    # Replay same Idempotency-Key + same body -> 200 cached
    replay = await client.post("/api/v1/transactions/transfer", json=payload, headers=tr_headers)
    assert replay.status_code == 200
    assert replay.json()["data"]["transfer_id"] == tr_id

    # Reuse same Idempotency-Key with DIFFERENT amount -> 409 conflict
    conflict = await client.post(
        "/api/v1/transactions/transfer",
        json={**payload, "amount": "3000.00"},
        headers=tr_headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    # Pay down ₹1,500 on credit card liability from savings
    cc_pay = await client.post(
        "/api/v1/transactions/transfer",
        json={
            "source_account_id": src_id,
            "destination_account_id": cc_id,
            "amount": "1500.00",
            "description": "Credit card bill payment",
        },
        headers=headers,
    )
    assert cc_pay.status_code == 201

    # Check reconciled balances:
    # Savings: 10000 - 2500 - 1500 = 6000
    # Wallet: 500 + 2500 = 3000
    # Credit Card: -4000 + 1500 = -2500 (2500 outstanding liability)
    assert (await client.get(f"/api/v1/accounts/{src_id}/balance", headers=headers)).json()["data"][
        "current_balance"
    ] == "6000.00"
    assert (await client.get(f"/api/v1/accounts/{dst_id}/balance", headers=headers)).json()["data"][
        "current_balance"
    ] == "3000.00"
    cc_bal = (await client.get(f"/api/v1/accounts/{cc_id}/balance", headers=headers)).json()["data"]
    assert cc_bal["current_balance"] == "-2500.00"
    assert cc_bal["outstanding_liability"] == "2500.00"
    assert cc_bal["is_reconciled"] is True

    # Verify internal transfers are NOT counted as income or expense in analytics
    overview = (
        await client.get("/api/v1/analytics/overview?period=monthly", headers=headers)
    ).json()["data"]
    assert overview["total_income"] == "0.00"
    assert overview["total_expenses"] == "0.00"
    assert overview["total_cash_and_bank_balance"] == "9000.00"
    assert overview["credit_card_liabilities"] == "2500.00"
    assert overview["net_available_balance"] == "6500.00"


async def test_transfer_validation_insufficient_balance_and_currency_mismatch(
    client: AsyncClient,
) -> None:
    """Rejects insufficient balance, identical source/dest, and currency mismatch."""
    headers, src_id, dst_id, _ = await _register_and_two_accounts(client, "trerrors@finpilot.ai")
    usd_acct = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "USD Account", "account_type": "current", "currency": "USD"},
            headers=headers,
        )
    ).json()["data"]["id"]

    same = await client.post(
        "/api/v1/transactions/transfer",
        json={"source_account_id": src_id, "destination_account_id": src_id, "amount": "100.00"},
        headers=headers,
    )
    assert same.status_code == 422

    insufficient = await client.post(
        "/api/v1/transactions/transfer",
        json={"source_account_id": src_id, "destination_account_id": dst_id, "amount": "50000.00"},
        headers=headers,
    )
    assert insufficient.status_code == 400
    assert insufficient.json()["error"]["code"] == "insufficient_balance"

    curr_mismatch = await client.post(
        "/api/v1/transactions/transfer",
        json={"source_account_id": src_id, "destination_account_id": usd_acct, "amount": "100.00"},
        headers=headers,
    )
    assert curr_mismatch.status_code == 400
    assert curr_mismatch.json()["error"]["code"] == "currency_mismatch"


async def test_transfer_rollback_on_mid_operation_failure(client: AsyncClient) -> None:
    """Simulated failure mid-transfer rolls back Transfer, Ledger, and Account balances."""
    headers, src_id, dst_id, _ = await _register_and_two_accounts(client, "rollback@finpilot.ai")

    with (
        patch(
            "app.modules.transactions.ledger_service.LedgerService.post_journal_entry",
            new=AsyncMock(side_effect=RuntimeError("Simulated ledger crash")),
        ),
        pytest.raises(RuntimeError, match="Simulated ledger crash"),
    ):
        await client.post(
            "/api/v1/transactions/transfer",
            json={
                "source_account_id": src_id,
                "destination_account_id": dst_id,
                "amount": "2000.00",
                "description": "Should roll back",
            },
            headers=headers,
        )

    # Balances must remain untouched
    assert (await client.get(f"/api/v1/accounts/{src_id}/balance", headers=headers)).json()["data"][
        "current_balance"
    ] == "10000.00"
    assert (await client.get(f"/api/v1/accounts/{dst_id}/balance", headers=headers)).json()["data"][
        "current_balance"
    ] == "500.00"

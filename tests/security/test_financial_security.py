"""Security tests for tenant isolation, IDOR defense, SQLi safety & payload tampering."""

from httpx import AsyncClient


async def _setup_user_with_data(client: AsyncClient, email: str) -> tuple[dict[str, str], str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPass123", "full_name": email.split("@")[0]},
    )
    user_id = reg.json()["data"]["user"]["id"]
    token = reg.json()["data"]["tokens"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    acct = await client.post(
        "/api/v1/accounts",
        json={"name": "Private Bank", "account_type": "savings", "opening_balance": "15000.00"},
        headers=headers,
    )
    acct_id = acct.json()["data"]["id"]

    tx = await client.post(
        "/api/v1/transactions",
        json={
            "account_id": acct_id,
            "transaction_type": "expense",
            "amount": "1200.00",
            "description": "Private Purchase",
        },
        headers=headers,
    )
    tx_id = tx.json()["data"]["id"]
    return headers, acct_id, tx_id, user_id  # type: ignore[return-value]


async def test_unauthenticated_financial_endpoints_rejected(client: AsyncClient) -> None:
    """All financial endpoints reject unauthenticated callers with 401."""
    assert (await client.get("/api/v1/accounts")).status_code == 401
    assert (await client.get("/api/v1/transactions")).status_code == 401
    assert (await client.get("/api/v1/categories")).status_code == 401
    assert (await client.get("/api/v1/analytics/overview")).status_code == 401


async def test_cross_user_idor_blocked_across_all_resources(client: AsyncClient) -> None:
    """User A cannot view, modify, reverse, or transfer against User B's resources."""
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "attacker@finpilot.ai",
            "password": "StrongPass123",
            "full_name": "Attacker",
        },
    )
    headers_a = {"Authorization": f"Bearer {reg_a.json()['data']['tokens']['access_token']}"}
    acct_a = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Attacker Acct", "account_type": "savings", "opening_balance": "5000.00"},
            headers=headers_a,
        )
    ).json()["data"]["id"]

    reg_b = await client.post(
        "/api/v1/auth/register",
        json={"email": "victim@finpilot.ai", "password": "StrongPass123", "full_name": "Victim"},
    )
    headers_b = {"Authorization": f"Bearer {reg_b.json()['data']['tokens']['access_token']}"}
    acct_b = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Victim Acct", "account_type": "savings", "opening_balance": "90000.00"},
            headers=headers_b,
        )
    ).json()["data"]["id"]
    tx_b = (
        await client.post(
            "/api/v1/transactions",
            json={
                "account_id": acct_b,
                "transaction_type": "expense",
                "amount": "1000.00",
                "description": "Victim Tx",
            },
            headers=headers_b,
        )
    ).json()["data"]["id"]
    cat_b = (
        await client.post(
            "/api/v1/categories",
            json={"name": "Victim Custom", "category_type": "expense"},
            headers=headers_b,
        )
    ).json()["data"]["id"]

    # Account IDOR attempts
    assert (await client.get(f"/api/v1/accounts/{acct_b}", headers=headers_a)).status_code == 404
    assert (
        await client.patch(f"/api/v1/accounts/{acct_b}", json={"name": "Stolen"}, headers=headers_a)
    ).status_code == 404
    assert (await client.delete(f"/api/v1/accounts/{acct_b}", headers=headers_a)).status_code == 404
    assert (
        await client.get(f"/api/v1/accounts/{acct_b}/balance", headers=headers_a)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/accounts/{acct_b}/transactions", headers=headers_a)
    ).status_code == 404

    # Transaction IDOR attempts
    assert (
        await client.post(
            "/api/v1/transactions",
            json={
                "account_id": acct_b,
                "transaction_type": "expense",
                "amount": "500.00",
                "description": "Unauthorized",
                "user_id": reg_b.json()["data"]["user"]["id"],  # injected user_id ignored!
            },
            headers=headers_a,
        )
    ).status_code == 404
    assert (await client.get(f"/api/v1/transactions/{tx_b}", headers=headers_a)).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/transactions/{tx_b}", json={"notes": "Tampered"}, headers=headers_a
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/transactions/{tx_b}", headers=headers_a)
    ).status_code == 404

    # Cross-user transfer attempts (both directions)
    assert (
        await client.post(
            "/api/v1/transactions/transfer",
            json={
                "source_account_id": acct_b,
                "destination_account_id": acct_a,
                "amount": "500.00",
            },
            headers=headers_a,
        )
    ).status_code == 404
    assert (
        await client.post(
            "/api/v1/transactions/transfer",
            json={
                "source_account_id": acct_a,
                "destination_account_id": acct_b,
                "amount": "500.00",
            },
            headers=headers_a,
        )
    ).status_code == 404

    # Cross-user category attempts
    assert (
        await client.patch(
            f"/api/v1/categories/{cat_b}", json={"name": "Hijacked"}, headers=headers_a
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/categories/{cat_b}", headers=headers_a)
    ).status_code == 404

    # Victim's balance must remain intact (90000 - 1000 = 89000)
    victim_bal = await client.get(f"/api/v1/accounts/{acct_b}/balance", headers=headers_b)
    assert victim_bal.json()["data"]["current_balance"] == "89000.00"


async def test_sql_injection_in_search_parameter_safely_neutralized(client: AsyncClient) -> None:
    """Malicious SQL search payloads return normal empty results without database errors."""
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "sqli@finpilot.ai", "password": "StrongPass123", "full_name": "SQLi Safe"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}

    resp = await client.get(
        "/api/v1/transactions",
        params={"search": "' OR '1'='1'; DROP TABLE transactions; --"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["data"] == []

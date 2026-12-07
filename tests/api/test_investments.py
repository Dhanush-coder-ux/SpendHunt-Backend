"""API tests for Investment portfolio tracking, transactions, and valuations."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Investor"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_investments_cost_basis_pnl_valuations_and_allocation(client: AsyncClient) -> None:
    headers = await _register(client, "invest@finpilot.ai")
    now = datetime.now(UTC)

    inv = (
        await client.post(
            "/api/v1/investments",
            json={
                "name": "TCS Stock",
                "asset_type": "stocks",
                "symbol": "TCS",
                "quantity": "10",
                "average_purchase_price": "3000.00",
                "currency": "INR",
                "purchase_date": (now - timedelta(days=30)).isoformat(),
            },
            headers=headers,
        )
    ).json()["data"]
    assert inv["invested_amount"] == "30000.00"
    assert inv["current_value"] == "30000.00"

    # Buy 10 more @ 3600 -> avg price 3300, invested 66000
    buy2 = await client.post(
        f"/api/v1/investments/{inv['id']}/transactions",
        json={
            "transaction_type": "buy",
            "quantity": "10",
            "unit_price": "3600.00",
            "transaction_date": (now - timedelta(days=15)).isoformat(),
        },
        headers=headers,
    )
    assert buy2.status_code == 201

    # Sell 5 @ 4000 -> cost basis 16500, proceeds 20000, realized_pnl = 3500.00
    sell1 = await client.post(
        f"/api/v1/investments/{inv['id']}/transactions",
        json={
            "transaction_type": "sell",
            "quantity": "5",
            "unit_price": "4000.00",
            "transaction_date": (now - timedelta(days=5)).isoformat(),
        },
        headers=headers,
    )
    assert sell1.status_code == 201
    assert sell1.json()["data"]["realized_pnl"] == "3500.00"

    # Oversell fails with 400
    bad_sell = await client.post(
        f"/api/v1/investments/{inv['id']}/transactions",
        json={
            "transaction_type": "sell",
            "quantity": "100",
            "unit_price": "4000.00",
            "transaction_date": now.isoformat(),
        },
        headers=headers,
    )
    assert bad_sell.status_code == 400

    # Market refresh without live provider configured fails closed with 502
    bad_mkt = await client.post(
        f"/api/v1/investments/{inv['id']}/valuations",
        json={"source": "market_provider"},
        headers=headers,
    )
    assert bad_mkt.status_code == 502

    # Manual valuation @ 4200/unit on 15 remaining shares = 63000.00
    val_resp = await client.post(
        f"/api/v1/investments/{inv['id']}/valuations",
        json={
            "unit_price": "4200.00",
            "valuation_date": now.isoformat(),
            "source": "user_provided",
        },
        headers=headers,
    )
    assert val_resp.status_code == 201
    assert val_resp.json()["data"]["total_value"] == "63000.00"

    portfolio = (
        await client.get("/api/v1/investments/portfolio?currency=INR", headers=headers)
    ).json()["data"]
    assert portfolio["holdings_count"] == 1
    assert portfolio["total_invested"] == "49500.00"
    assert portfolio["total_current_value"] == "63000.00"
    assert portfolio["total_unrealized_pnl"] == "13500.00"
    assert portfolio["total_realized_pnl"] == "3500.00"
    assert portfolio["total_pnl"] == "17000.00"

    alloc = await client.get("/api/v1/investments/allocation?currency=INR", headers=headers)
    assert alloc.status_code == 200
    assert alloc.json()["data"]["allocations"][0]["percentage_share"] == "100.00"

    perf = await client.get("/api/v1/investments/performance?currency=INR", headers=headers)
    assert perf.status_code == 200
    assert len(perf.json()["data"]["points"]) >= 2

    # Archive on DELETE
    assert (
        await client.delete(f"/api/v1/investments/{inv['id']}", headers=headers)
    ).status_code == 200

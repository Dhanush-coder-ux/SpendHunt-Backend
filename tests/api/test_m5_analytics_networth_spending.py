"""API tests for Milestone 5 Net Worth, Spending Intelligence, and Cash Flow endpoints."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Intel Tester"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_overview_net_worth_spending_and_cashflow_intelligence(
    client: AsyncClient,
) -> None:
    headers = await _register(client, "intel_core@finpilot.ai")
    now = datetime.now(UTC)
    tx_now = now - timedelta(hours=2)

    # 1. Accounts: Savings 100000 + Wallet 5000, Credit Card liability 10000
    sav = (
        await client.post(
            "/api/v1/accounts",
            json={
                "name": "HDFC Savings",
                "account_type": "savings",
                "opening_balance": "100000.00",
            },
            headers=headers,
        )
    ).json()["data"]
    wal = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Wallet", "account_type": "digital_wallet", "opening_balance": "5000.00"},
            headers=headers,
        )
    ).json()["data"]
    await client.post(
        "/api/v1/accounts",
        json={"name": "ICICI Card", "account_type": "credit_card", "opening_balance": "10000.00"},
        headers=headers,
    )

    # 2. Savings Goal (must NOT be double-counted in Net Worth assets)
    await client.post(
        "/api/v1/savings/goals",
        json={
            "name": "Emergency Reserve",
            "target_amount": "50000.00",
            "current_amount": "20000.00",
            "target_date": (now + timedelta(days=180)).isoformat(),
        },
        headers=headers,
    )

    # 3. Investment: 40000 invested, 48000 valued
    inv = (
        await client.post(
            "/api/v1/investments",
            json={
                "name": "Nifty Index",
                "asset_type": "mutual_funds",
                "quantity": "100",
                "average_purchase_price": "400.00",
                "current_unit_price": "480.00",
                "purchase_date": (now - timedelta(days=40)).isoformat(),
            },
            headers=headers,
        )
    ).json()["data"]
    assert inv["current_value"] == "48000.00"

    # 4. Loan: 25000 liability
    await client.post(
        "/api/v1/loans",
        json={
            "name": "Edu Loan",
            "loan_type": "education",
            "principal_amount": "25000.00",
            "annual_interest_rate": "8.00",
            "tenure_months": 12,
            "start_date": (now - timedelta(days=5)).isoformat(),
        },
        headers=headers,
    )

    # 5. Internal transfer (must NEVER inflate income/expenses)
    tr = await client.post(
        "/api/v1/transactions/transfer",
        json={
            "source_account_id": sav["id"],
            "destination_account_id": wal["id"],
            "amount": "5000.00",
            "description": "Transfer to wallet",
        },
        headers=headers,
    )
    assert tr.status_code == 201

    # 6. Income + recurring merchant expenses + 1 clear statistical anomaly expense
    cat_food = (
        await client.post(
            "/api/v1/categories",
            json={"name": "Dining", "category_type": "expense"},
            headers=headers,
        )
    ).json()["data"]

    await client.post(
        "/api/v1/transactions",
        json={
            "account_id": sav["id"],
            "transaction_type": "income",
            "amount": "80000.00",
            "description": "Salary",
            "transaction_date": tx_now.isoformat(),
        },
        headers=headers,
    )
    for days_ago, amt in [(3, "500.00"), (2, "520.00"), (1, "480.00"), (0, "15000.00")]:
        await client.post(
            "/api/v1/transactions",
            json={
                "account_id": sav["id"],
                "transaction_type": "expense",
                "amount": amt,
                "description": "Cafe Meal",
                "merchant": "Swiggy" if days_ago > 0 else "Luxury Catering",
                "category_id": cat_food["id"],
                "transaction_date": (tx_now - timedelta(days=days_ago)).isoformat(),
            },
            headers=headers,
        )

    # Cash & Bank balance: 100000 + 5000 + 80000 - 16500 = 168500.00
    # Assets: 168500.00 + 48000.00 = 216500.00 (no double count from 20000 savings goal!)
    # Liabilities: 10000.00 (CC) + 25000.00 (Loan) = 35000.00
    # Net Worth: 216500.00 - 35000.00 = 181500.00
    nw = (await client.get("/api/v1/analytics/net-worth?currency=INR", headers=headers)).json()[
        "data"
    ]
    assert nw["cash_and_bank_balance"] == "168500.00"
    assert nw["investment_value"] == "48000.00"
    assert nw["total_assets"] == "216500.00"
    assert nw["credit_card_liabilities"] == "10000.00"
    assert nw["loan_outstanding"] == "25000.00"
    assert nw["net_worth"] == "181500.00"
    assert nw["missing_valuation_count"] == 1  # Investment only has initial snapshot

    nw_hist = await client.get(
        "/api/v1/analytics/net-worth/history?months=4&currency=INR", headers=headers
    )
    assert nw_hist.status_code == 200
    assert len(nw_hist.json()["data"]["points"]) == 4

    nw_bd = (
        await client.get("/api/v1/analytics/net-worth/breakdown?currency=INR", headers=headers)
    ).json()["data"]
    assert nw_bd["net_worth"] == "181500.00"
    assert Decimal(nw_bd["investment_contribution_percent"]) > Decimal("0.00")

    # Overview includes M3 fields + M5 balance sheet
    ov = (
        await client.get("/api/v1/analytics/overview?period=monthly&currency=INR", headers=headers)
    ).json()["data"]
    assert ov["total_income"] == "80000.00"
    assert ov["total_expenses"] == "16500.00"
    assert ov["net_worth"] == "181500.00"

    # Spending intelligence & anomaly detection
    sp = (await client.get("/api/v1/analytics/spending?currency=INR", headers=headers)).json()[
        "data"
    ]
    assert sp["total_spent"] == "16500.00"
    assert any(
        m["merchant_name"] == "Swiggy" and m["is_recurring_candidate"]
        for m in sp["recurring_identified"]
    )

    assert (
        await client.get("/api/v1/analytics/spending/trends?granularity=daily", headers=headers)
    ).status_code == 200
    assert (
        await client.get("/api/v1/analytics/spending/categories", headers=headers)
    ).status_code == 200
    merchants = (await client.get("/api/v1/analytics/spending/merchants", headers=headers)).json()[
        "data"
    ]
    assert merchants["items"][0]["merchant_name"] == "Luxury Catering"

    anomalies = (await client.get("/api/v1/analytics/spending/anomalies", headers=headers)).json()[
        "data"
    ]
    assert anomalies["status"] == "evaluated"
    assert len(anomalies["anomalies"]) >= 1
    assert anomalies["anomalies"][0]["amount"] == "15000.00"

    # Cash flow history & upcoming obligations
    cf_hist = await client.get(
        "/api/v1/analytics/cashflow/history?months=3&currency=INR", headers=headers
    )
    assert cf_hist.status_code == 200
    assert cf_hist.json()["data"]["series"][-1]["income"] == "80000.00"

    cf_up = (
        await client.get("/api/v1/analytics/cashflow/upcoming?days_ahead=35", headers=headers)
    ).json()["data"]
    assert Decimal(cf_up["loan_emi_total"]) > Decimal("0.00")
    assert cf_up["data_type"] == "estimated"

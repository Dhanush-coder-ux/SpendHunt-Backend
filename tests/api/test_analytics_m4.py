"""API tests for Milestone 4 extended financial analytics endpoints."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Analytics Tester"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_milestone4_analytics_endpoints(client: AsyncClient) -> None:
    headers = await _register(client, "analytics_m4@finpilot.ai")
    now = datetime.now(UTC)

    # Seed 1 credit card, 1 budget, 1 goal, 1 investment, 1 loan, 1 subscription
    await client.post(
        "/api/v1/accounts",
        json={
            "name": "Credit Card",
            "account_type": "credit_card",
            "opening_balance": "5000.00",
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/budgets",
        json={
            "name": "Monthly Spend",
            "total_amount": "15000.00",
            "start_date": (now - timedelta(days=5)).isoformat(),
            "end_date": (now + timedelta(days=25)).isoformat(),
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/savings/goals",
        json={
            "name": "Bike",
            "target_amount": "50000.00",
            "target_date": (now + timedelta(days=120)).isoformat(),
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/investments",
        json={
            "name": "Gold ETF",
            "asset_type": "gold",
            "quantity": "10",
            "average_purchase_price": "1000.00",
            "current_unit_price": "1100.00",
            "purchase_date": now.isoformat(),
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/loans",
        json={
            "name": "Car Loan",
            "loan_type": "vehicle",
            "principal_amount": "100000.00",
            "annual_interest_rate": "9.00",
            "tenure_months": 12,
            "start_date": now.isoformat(),
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/subscriptions",
        json={
            "name": "Gym",
            "amount": "1500.00",
            "billing_cycle": "monthly",
            "start_date": now.isoformat(),
            "next_billing_date": (now + timedelta(days=10)).isoformat(),
        },
        headers=headers,
    )

    for path in [
        "/api/v1/analytics/budget-performance?currency=INR",
        "/api/v1/analytics/savings-progress?currency=INR",
        "/api/v1/analytics/investment-performance?currency=INR",
        "/api/v1/analytics/loan-liabilities?currency=INR",
        "/api/v1/analytics/recurring-expenses?currency=INR",
        "/api/v1/analytics/financial-obligations?currency=INR",
    ]:
        resp = await client.get(path, headers=headers)
        assert resp.status_code == 200, f"{path} failed: {resp.text}"

    obligations = (
        await client.get("/api/v1/analytics/financial-obligations?currency=INR", headers=headers)
    ).json()["data"]
    assert obligations["credit_card_liabilities"] == "5000.00"
    assert obligations["total_debt_outstanding"] == "105000.00"
    assert obligations["monthly_recurring_subscriptions"] == "1500.00"

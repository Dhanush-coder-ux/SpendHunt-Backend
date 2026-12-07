"""API tests for Financial Health, Forecasting, Insights, Reports, and AI Facade."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.intelligence import FinancialIntelligenceFacade


async def _register(client: AsyncClient, email: str) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "M5 User"},
    )
    assert reg.status_code == 201
    data = reg.json()["data"]
    return {"Authorization": f"Bearer {data['tokens']['access_token']}"}, data["user"]["id"]


async def test_health_forecast_insights_reports_and_ai_facade(
    client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    headers, user_id_str = await _register(client, "m5full@finpilot.ai")
    now = datetime.now(UTC)

    # 1. Insufficient data checks before recording transactions
    health_empty = (
        await client.get("/api/v1/analytics/financial-health?currency=INR", headers=headers)
    ).json()["data"]
    assert health_empty["status"] == "insufficient_data"
    assert health_empty["overall_score"] is None

    fc_empty = (
        await client.get("/api/v1/analytics/forecast?currency=INR", headers=headers)
    ).json()["data"]
    assert fc_empty["status"] == "insufficient_data"
    assert fc_empty["confidence"] == "none"

    # 2. Seed real activity across 3 months
    acct = (
        await client.post(
            "/api/v1/accounts",
            json={
                "name": "Primary Bank",
                "account_type": "savings",
                "opening_balance": "150000.00",
            },
            headers=headers,
        )
    ).json()["data"]
    cat_food = (
        await client.post(
            "/api/v1/categories",
            json={"name": "Groceries Test", "category_type": "expense"},
            headers=headers,
        )
    ).json()["data"]

    for m_back, inc_amt, exp_amt in [
        (65, "80000.00", "25000.00"),
        (35, "82000.00", "28000.00"),
        (2, "85000.00", "45000.00"),
    ]:
        tx_dt = now - timedelta(days=m_back)
        await client.post(
            "/api/v1/transactions",
            json={
                "account_id": acct["id"],
                "transaction_type": "income",
                "amount": inc_amt,
                "description": "Monthly Salary",
                "transaction_date": tx_dt.isoformat(),
            },
            headers=headers,
        )
        await client.post(
            "/api/v1/transactions",
            json={
                "account_id": acct["id"],
                "transaction_type": "expense",
                "amount": exp_amt,
                "description": "Monthly Groceries",
                "category_id": cat_food["id"],
                "transaction_date": tx_dt.isoformat(),
            },
            headers=headers,
        )

    # Active budget breached, savings goal lagging, active subscription, upcoming loan
    await client.post(
        "/api/v1/budgets",
        json={
            "name": "Monthly Grocery Cap",
            "total_amount": "40000.00",
            "start_date": (now - timedelta(days=5)).isoformat(),
            "end_date": (now + timedelta(days=25)).isoformat(),
            "categories": [{"category_id": cat_food["id"], "allocated_amount": "40000.00"}],
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/savings/goals",
        json={
            "name": "House Downpayment",
            "target_amount": "500000.00",
            "current_amount": "10000.00",
            "target_date": (now + timedelta(days=180)).isoformat(),
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/subscriptions",
        json={
            "name": "Cloud Workspace",
            "amount": "1200.00",
            "billing_cycle": "monthly",
            "start_date": (now - timedelta(days=20)).isoformat(),
            "next_billing_date": (now + timedelta(days=5)).isoformat(),
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/loans",
        json={
            "name": "Scooter Loan",
            "loan_type": "vehicle",
            "principal_amount": "40000.00",
            "annual_interest_rate": "10.00",
            "tenure_months": 12,
            "start_date": (now - timedelta(days=28)).isoformat(),
        },
        headers=headers,
    )

    # 3. Financial Health Score & History
    health = (
        await client.get("/api/v1/analytics/financial-health?currency=INR", headers=headers)
    ).json()["data"]
    assert health["status"] == "computed"
    assert 0 <= health["overall_score"] <= 100
    assert len(health["components"]) == 5

    health_hist = (
        await client.get("/api/v1/analytics/financial-health/history?currency=INR", headers=headers)
    ).json()["data"]
    assert len(health_hist["snapshots"]) == 1

    # 4. Forecasting & Scenario simulation
    fc = (
        await client.get(
            "/api/v1/analytics/forecast?months_ahead=3&method=exponential_smoothing",
            headers=headers,
        )
    ).json()["data"]
    assert fc["status"] == "computed"
    assert fc["observations_months"] >= 2
    assert any(p["data_type"] == "actual" for p in fc["series"])
    assert any(p["data_type"] == "forecasted" for p in fc["series"])

    fc_exp = await client.get("/api/v1/analytics/forecast/expenses", headers=headers)
    assert fc_exp.status_code == 200
    fc_sav = await client.get("/api/v1/analytics/forecast/savings", headers=headers)
    assert fc_sav.status_code == 200
    assert len(fc_sav.json()["data"]["goals"]) == 1

    scen = (
        await client.post(
            "/api/v1/analytics/forecast/scenario",
            json={
                "currency": "INR",
                "months_ahead": 6,
                "expense_reduction_percent": "20.00",
                "extra_monthly_income": "10000.00",
            },
            headers=headers,
        )
    ).json()["data"]
    assert Decimal(scen["monthly_savings_gain"]) > Decimal("0.00")

    # 5. Insights Engine & Deduplication
    ins_first = (await client.get("/api/v1/insights?currency=INR", headers=headers)).json()
    assert len(ins_first["data"]) >= 3
    first_id = ins_first["data"][0]["id"]
    total_before = ins_first["meta"]["total_items"]

    # Calling again must NOT duplicate existing period insights
    ins_second = (await client.get("/api/v1/insights?currency=INR", headers=headers)).json()
    assert ins_second["meta"]["total_items"] == total_before

    # Mark single insight read & retrieve detail
    read_resp = await client.patch(f"/api/v1/insights/{first_id}/read", headers=headers)
    assert read_resp.status_code == 200
    assert read_resp.json()["data"]["status"] == "read"
    detail_ins = await client.get(f"/api/v1/insights/{first_id}", headers=headers)
    assert detail_ins.status_code == 200

    # 6. Reports Engine (PDF & CSV async generation + download)
    for fmt, r_type, magic in [
        ("pdf", "monthly", b"%PDF-1.4"),
        ("csv", "quarterly", b"Section,Metric / Name"),
    ]:
        create_rep = await client.post(
            "/api/v1/reports",
            json={"report_type": r_type, "export_format": fmt, "currency": "INR"},
            headers=headers,
        )
        assert create_rep.status_code == 202
        rep_id = create_rep.json()["data"]["id"]

        meta_resp = await client.get(f"/api/v1/reports/{rep_id}", headers=headers)
        assert meta_resp.status_code == 200
        assert meta_resp.json()["data"]["status"] == "completed"

        dl = await client.get(f"/api/v1/reports/{rep_id}/download", headers=headers)
        assert dl.status_code == 200
        assert dl.content.startswith(magic)

    # 7. Verify AI-ready FinancialIntelligenceFacade methods cleanly
    from uuid import UUID

    uid = UUID(user_id_str)
    async with db_session_factory() as session:
        facade = FinancialIntelligenceFacade(session)
        assert (await facade.get_financial_overview(user_id=uid)).net_worth is not None
        assert (await facade.get_net_worth(user_id=uid)).currency == "INR"
        assert (await facade.get_spending_analysis(user_id=uid)).total_spent >= Decimal("0.00")
        assert (await facade.get_cashflow(user_id=uid)).currency == "INR"
        assert (await facade.get_budget_status(user_id=uid)).active_budgets_count == 1
        assert (await facade.get_financial_health(user_id=uid)).status == "computed"
        assert (await facade.get_financial_forecast(user_id=uid)).status == "computed"
        assert len(await facade.get_financial_insights(user_id=uid)) >= 3

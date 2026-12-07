"""API tests for Loans, EMI calculation, amortization schedule, and repayments."""

from datetime import UTC, datetime
from decimal import Decimal

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Borrower"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_loans_emi_schedule_idempotent_repayment_and_close(client: AsyncClient) -> None:
    headers = await _register(client, "loans@finpilot.ai")
    now = datetime(2026, 1, 15, tzinfo=UTC)

    # 1. Stateless EMI & prepayment calculation
    calc = await client.post(
        "/api/v1/loans/calculate-emi",
        json={
            "principal_amount": "500000.00",
            "annual_interest_rate": "10.00",
            "tenure_months": 24,
            "extra_monthly_payment": "2000.00",
        },
        headers=headers,
    )
    assert calc.status_code == 200
    calc_data = calc.json()["data"]
    assert calc_data["emi_amount"] == "23072.46"
    assert Decimal(calc_data["interest_saved"]) > Decimal("0.00")

    # 2. Create bank account & short 3-month loan
    acct = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Salary Bank", "account_type": "savings", "opening_balance": "100000.00"},
            headers=headers,
        )
    ).json()["data"]

    loan = (
        await client.post(
            "/api/v1/loans",
            json={
                "name": "Gadget Loan",
                "loan_type": "personal",
                "lender": "Bajaj Finance",
                "principal_amount": "30000.00",
                "annual_interest_rate": "12.00",
                "tenure_months": 3,
                "start_date": now.isoformat(),
                "currency": "INR",
            },
            headers=headers,
        )
    ).json()["data"]
    assert len(loan["installments"]) == 3
    first_emi = loan["installments"][0]["total_amount"]

    # 3. Record 1st EMI linked to bank account with Idempotency-Key
    pay_headers = {**headers, "Idempotency-Key": "emi-1"}
    pay_payload = {
        "amount": first_emi,
        "payment_date": datetime.now(UTC).isoformat(),
        "account_id": acct["id"],
    }
    p1 = await client.post(
        f"/api/v1/loans/{loan['id']}/payments", json=pay_payload, headers=pay_headers
    )
    assert p1.status_code == 201
    assert p1.json()["data"]["transaction_id"] is not None

    replay = await client.post(
        f"/api/v1/loans/{loan['id']}/payments", json=pay_payload, headers=pay_headers
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == p1.json()["data"]["id"]

    # Pay remaining principal + current installment interest via prepayment to close loan
    loan_mid = (await client.get(f"/api/v1/loans/{loan['id']}", headers=headers)).json()["data"]
    next_inst = loan_mid["installments"][1]
    payoff_amt = (
        Decimal(loan_mid["outstanding_principal"]) + Decimal(next_inst["interest_component"])
    ).quantize(Decimal("0.01"))

    p_close = await client.post(
        f"/api/v1/loans/{loan['id']}/payments",
        json={"amount": str(payoff_amt), "account_id": acct["id"]},
        headers=headers,
    )
    assert p_close.status_code == 201

    loan_closed = (await client.get(f"/api/v1/loans/{loan['id']}", headers=headers)).json()["data"]
    assert loan_closed["status"] == "closed"
    assert loan_closed["outstanding_principal"] == "0.00"

    # Subsequent payment on closed loan rejected with 400
    after_close = await client.post(
        f"/api/v1/loans/{loan['id']}/payments",
        json={"amount": "100.00"},
        headers=headers,
    )
    assert after_close.status_code == 400

    bal = (await client.get(f"/api/v1/accounts/{acct['id']}/balance", headers=headers)).json()[
        "data"
    ]
    assert bal["is_reconciled"] is True

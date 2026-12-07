"""API tests for Savings Goals, contributions, idempotency, and real transfers."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Savings Tester"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_savings_goal_contributions_idempotency_and_transfer(client: AsyncClient) -> None:
    headers = await _register(client, "savings@finpilot.ai")
    now = datetime.now(UTC)

    acct_src = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Checking", "account_type": "current", "opening_balance": "30000.00"},
            headers=headers,
        )
    ).json()["data"]
    acct_vault = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Vault", "account_type": "savings", "opening_balance": "5000.00"},
            headers=headers,
        )
    ).json()["data"]

    goal = (
        await client.post(
            "/api/v1/savings/goals",
            json={
                "name": "Japan Trip",
                "target_amount": "20000.00",
                "currency": "INR",
                "target_date": (now + timedelta(days=180)).isoformat(),
                "category": "Travel",
                "icon_name": "flight",
            },
            headers=headers,
        )
    ).json()["data"]
    assert goal["current_amount"] == "0.00"

    # Commitment deposit with Idempotency-Key
    c_headers = {**headers, "Idempotency-Key": "goal-dep-1"}
    c_payload = {
        "amount": "5000.00",
        "contribution_type": "deposit",
        "contribution_date": now.isoformat(),
        "notes": "First saving",
    }
    dep1 = await client.post(
        f"/api/v1/savings/goals/{goal['id']}/contributions", json=c_payload, headers=c_headers
    )
    assert dep1.status_code == 201
    replay = await client.post(
        f"/api/v1/savings/goals/{goal['id']}/contributions", json=c_payload, headers=c_headers
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == dep1.json()["data"]["id"]

    # Withdrawal larger than current_amount fails
    bad_w = await client.post(
        f"/api/v1/savings/goals/{goal['id']}/contributions",
        json={"amount": "9000.00", "contribution_type": "withdrawal"},
        headers=headers,
    )
    assert bad_w.status_code == 400

    # Contribution backed by real double-entry core Transfer
    xfer_dep = await client.post(
        f"/api/v1/savings/goals/{goal['id']}/contributions",
        json={
            "amount": "15000.00",
            "contribution_type": "deposit",
            "execute_account_transfer": True,
            "source_account_id": acct_src["id"],
            "destination_account_id": acct_vault["id"],
        },
        headers={**headers, "Idempotency-Key": "goal-dep-2"},
    )
    assert xfer_dep.status_code == 201
    assert xfer_dep.json()["data"]["transaction_id"] is not None

    # Goal reached 20000/20000 -> completed & accounts reconciled
    goal_after = (await client.get(f"/api/v1/savings/goals/{goal['id']}", headers=headers)).json()[
        "data"
    ]
    assert goal_after["current_amount"] == "20000.00"
    assert goal_after["is_completed"] is True
    assert goal_after["status"] == "completed"

    bal_src = (
        await client.get(f"/api/v1/accounts/{acct_src['id']}/balance", headers=headers)
    ).json()["data"]
    bal_vault = (
        await client.get(f"/api/v1/accounts/{acct_vault['id']}/balance", headers=headers)
    ).json()["data"]
    assert bal_src["current_balance"] == "15000.00"
    assert bal_vault["current_balance"] == "20000.00"
    assert bal_src["is_reconciled"] is True
    assert bal_vault["is_reconciled"] is True

    # Progress & Overview
    assert (
        await client.get(f"/api/v1/savings/goals/{goal['id']}/progress", headers=headers)
    ).status_code == 200
    overview = (await client.get("/api/v1/savings/overview?currency=INR", headers=headers)).json()[
        "data"
    ]
    assert overview["completed_goals"] == 1
    assert overview["total_saved_amount"] == "20000.00"

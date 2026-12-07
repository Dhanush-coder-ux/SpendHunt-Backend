"""API tests for Subscriptions, lifecycle state changes, upcoming, and notifications."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Sub Tester"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


async def test_subscriptions_lifecycle_and_notifications(client: AsyncClient) -> None:
    headers = await _register(client, "subs@finpilot.ai")
    now = datetime.now(UTC)

    sub = (
        await client.post(
            "/api/v1/subscriptions",
            json={
                "name": "Netflix",
                "amount": "649.00",
                "currency": "INR",
                "billing_cycle": "monthly",
                "billing_interval": 1,
                "start_date": (now - timedelta(days=25)).isoformat(),
                "next_billing_date": (now + timedelta(days=5)).isoformat(),
                "reminder_enabled": True,
            },
            headers=headers,
        )
    ).json()["data"]
    assert sub["monthly_equivalent"] == "649.00"
    assert sub["yearly_equivalent"] == "7788.00"

    upcoming = (
        await client.get(
            "/api/v1/subscriptions/upcoming?days_ahead=30&currency=INR", headers=headers
        )
    ).json()["data"]
    assert len(upcoming["renewals"]) == 1
    assert upcoming["total_due_amount"] == "649.00"

    # Pause & Resume
    paused = await client.post(f"/api/v1/subscriptions/{sub['id']}/pause", headers=headers)
    assert paused.status_code == 200
    assert paused.json()["data"]["status"] == "paused"

    resumed = await client.post(f"/api/v1/subscriptions/{sub['id']}/resume", headers=headers)
    assert resumed.status_code == 200
    assert resumed.json()["data"]["status"] == "active"

    overview = (
        await client.get("/api/v1/subscriptions/overview?currency=INR", headers=headers)
    ).json()["data"]
    assert overview["active_count"] == 1
    assert overview["monthly_recurring_total"] == "649.00"

    # Cancel -> cannot resume
    cancelled = await client.post(f"/api/v1/subscriptions/{sub['id']}/cancel", headers=headers)
    assert cancelled.status_code == 200
    bad_resume = await client.post(f"/api/v1/subscriptions/{sub['id']}/resume", headers=headers)
    assert bad_resume.status_code == 400

    # Notifications endpoints reachable cleanly
    notif_list = await client.get("/api/v1/notifications", headers=headers)
    assert notif_list.status_code == 200
    read_all = await client.post("/api/v1/notifications/read-all", headers=headers)
    assert read_all.status_code == 200

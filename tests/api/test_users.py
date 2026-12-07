"""API tests for user profile, preferences, and session endpoints."""

from httpx import AsyncClient


async def test_user_profile_preferences_and_session_revocation(client: AsyncClient) -> None:
    """Authenticated user can read/update profile, preferences, and revoke own sessions."""
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "profile@example.com",
            "password": "StrongPass123",
            "full_name": "Dhanush Kumar",
        },
    )
    assert reg.status_code == 201
    token1 = reg.json()["data"]["tokens"]["access_token"]

    # Create a second session
    login2 = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "profile@example.com",
            "password": "StrongPass123",
            "device_name": "Web Dashboard",
        },
    )
    token2 = login2.json()["data"]["tokens"]["access_token"]
    session2_id = login2.json()["data"]["tokens"]["session_id"]

    # Profile GET & PATCH
    prof_get = await client.get(
        "/api/v1/users/profile",
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert prof_get.status_code == 200
    assert prof_get.json()["data"]["full_name"] == "Dhanush Kumar"

    prof_patch = await client.patch(
        "/api/v1/users/profile",
        headers={"Authorization": f"Bearer {token1}"},
        json={
            "full_name": "Dhanush K.",
            "primary_goal": "Emergency Fund & Wealth",
            "monthly_income": "125000.50",
        },
    )
    assert prof_patch.status_code == 200
    assert prof_patch.json()["data"]["full_name"] == "Dhanush K."
    assert prof_patch.json()["data"]["monthly_income"] == "125000.50"

    # Preferences GET & PATCH
    prefs_get = await client.get(
        "/api/v1/users/preferences",
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert prefs_get.status_code == 200
    assert prefs_get.json()["data"]["preferred_currency"] == "INR"
    assert prefs_get.json()["data"]["timezone"] == "Asia/Kolkata"

    prefs_patch = await client.patch(
        "/api/v1/users/preferences",
        headers={"Authorization": f"Bearer {token1}"},
        json={
            "preferred_currency": "USD",
            "appearance": "dark",
            "hide_balance": True,
        },
    )
    assert prefs_patch.status_code == 200
    assert prefs_patch.json()["data"]["preferred_currency"] == "USD"
    assert prefs_patch.json()["data"]["is_dark_mode"] is True
    assert prefs_patch.json()["data"]["hide_balance"] is True

    # List sessions and revoke session 2 from session 1
    sessions_resp = await client.get(
        "/api/v1/users/sessions",
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert sessions_resp.status_code == 200
    sessions = sessions_resp.json()["data"]
    assert len(sessions) == 2
    assert sum(1 for s in sessions if s["is_current"]) == 1

    del_resp = await client.delete(
        f"/api/v1/users/sessions/{session2_id}",
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert del_resp.status_code == 200

    # Session 2's access token is now rejected
    me2 = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert me2.status_code == 401

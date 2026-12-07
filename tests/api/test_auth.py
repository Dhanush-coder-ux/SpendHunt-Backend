"""End-to-end API tests for authentication endpoints and flows."""

from httpx import AsyncClient

from app.integrations.email import DevelopmentEmailProvider
from tests.conftest import extract_token_from_email_body


async def _register_user(
    client: AsyncClient,
    *,
    email: str = "dhanush@finpilot.ai",
    password: str = "StrongPass123",
    full_name: str = "Dhanush Kumar",
) -> dict[str, object]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": full_name,
        },
    )
    assert response.status_code == 201
    return response.json()["data"]  # type: ignore[no-any-return]


async def test_register_success_creates_defaults_and_sends_verification(
    client: AsyncClient,
    dev_email_provider: DevelopmentEmailProvider,
) -> None:
    """Registration returns tokens, INR default currency, and records verification email."""
    data = await _register_user(client, email="  Dhanush@Example.com  ")

    user = data["user"]
    tokens = data["tokens"]
    assert user["email"] == "dhanush@example.com"  # type: ignore[index]
    assert user["full_name"] == "Dhanush Kumar"  # type: ignore[index]
    assert user["preferred_currency"] == "INR"  # type: ignore[index]
    assert user["is_verified"] is False  # type: ignore[index]
    assert tokens["access_token"]  # type: ignore[index]
    assert tokens["refresh_token"]  # type: ignore[index]
    assert len(dev_email_provider.outbox) == 1
    assert dev_email_provider.outbox[0].template_name == "email_verification"


async def test_duplicate_email_registration_rejected(client: AsyncClient) -> None:
    """Registering with an existing normalized email returns 409 Conflict."""
    await _register_user(client, email="dup@example.com")
    duplicate = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "DUP@example.com",
            "password": "StrongPass123",
            "full_name": "Another User",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "email_already_registered"


async def test_login_success_and_wrong_password_failure(client: AsyncClient) -> None:
    """Valid login issues tokens; bad password returns 401 without disclosing existence."""
    await _register_user(client, email="login@example.com", password="CorrectPass123")

    bad_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "login@example.com", "password": "WrongPassword1"},
    )
    assert bad_resp.status_code == 401
    assert bad_resp.json()["error"]["code"] == "invalid_credentials"

    ok_resp = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "login@example.com",
            "password": "CorrectPass123",
            "device_name": "Pixel 8 Pro",
        },
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()["data"]
    assert body["tokens"]["access_token"]
    assert body["user"]["last_login_at"] is not None


async def test_auth_me_returns_current_user(client: AsyncClient) -> None:
    """GET /auth/me resolves identity exclusively from the Bearer token."""
    data = await _register_user(client, email="me@example.com")
    access_token = data["tokens"]["access_token"]  # type: ignore[index]

    resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["email"] == "me@example.com"


async def test_email_verification_and_resend_flow(
    client: AsyncClient,
    dev_email_provider: DevelopmentEmailProvider,
) -> None:
    """Verification token marks user verified and cannot be reused."""
    data = await _register_user(client, email="verify@example.com")
    access_token = data["tokens"]["access_token"]  # type: ignore[index]

    resend = await client.post(
        "/api/v1/auth/resend-verification",
        json={"email": "verify@example.com"},
    )
    assert resend.status_code == 200
    assert len(dev_email_provider.outbox) == 2

    token = extract_token_from_email_body(dev_email_provider.outbox[-1].text_body)
    verify_resp = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert verify_resp.status_code == 200

    me_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_resp.json()["data"]["is_verified"] is True

    # Reusing the same verification token must fail
    reuse_resp = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert reuse_resp.status_code == 422


async def test_forgot_and_reset_password_flow(
    client: AsyncClient,
    dev_email_provider: DevelopmentEmailProvider,
) -> None:
    """Password reset invalidates old sessions, updates password, and is non-enumerating."""
    data = await _register_user(client, email="reset@example.com", password="OldPassword1")
    old_access = data["tokens"]["access_token"]  # type: ignore[index]

    # Nonexistent email must still return generic 200
    unknown_resp = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "nobody@example.com"},
    )
    assert unknown_resp.status_code == 200

    forgot_resp = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "reset@example.com"},
    )
    assert forgot_resp.status_code == 200
    reset_token = extract_token_from_email_body(dev_email_provider.outbox[-1].text_body)

    reset_resp = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "new_password": "NewPassword2"},
    )
    assert reset_resp.status_code == 200

    # Prior session/access token must be revoked after password reset
    me_old = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {old_access}"},
    )
    assert me_old.status_code == 401

    # Old password fails, new password succeeds
    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "reset@example.com", "password": "OldPassword1"},
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "reset@example.com", "password": "NewPassword2"},
    )
    assert new_login.status_code == 200


async def test_change_password_and_logout_flows(client: AsyncClient) -> None:
    """Authenticated password change, single logout, and logout-all revoke sessions."""
    reg = await _register_user(client, email="pwchange@example.com", password="InitPassword1")
    access1 = reg["tokens"]["access_token"]  # type: ignore[index]

    login2 = await client.post(
        "/api/v1/auth/login",
        json={"email": "pwchange@example.com", "password": "InitPassword1"},
    )
    access2 = login2.json()["data"]["tokens"]["access_token"]

    # Logout session 1 only
    logout_resp = await client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {access1}"},
    )
    assert logout_resp.status_code == 200

    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access1}"})
    ).status_code == 401
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access2}"})
    ).status_code == 200

    # Change password using session 2
    chg = await client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {access2}"},
        json={"current_password": "InitPassword1", "new_password": "UpdatedPassword2"},
    )
    assert chg.status_code == 200

    # Session 2 is now revoked too
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access2}"})
    ).status_code == 401

    # Login with new password & test logout-all
    relogin1 = await client.post(
        "/api/v1/auth/login",
        json={"email": "pwchange@example.com", "password": "UpdatedPassword2"},
    )
    relogin2 = await client.post(
        "/api/v1/auth/login",
        json={"email": "pwchange@example.com", "password": "UpdatedPassword2"},
    )
    t1 = relogin1.json()["data"]["tokens"]["access_token"]
    t2 = relogin2.json()["data"]["tokens"]["access_token"]

    logout_all = await client.post(
        "/api/v1/auth/logout-all",
        headers={"Authorization": f"Bearer {t1}"},
    )
    assert logout_all.status_code == 200
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {t1}"})
    ).status_code == 401
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {t2}"})
    ).status_code == 401

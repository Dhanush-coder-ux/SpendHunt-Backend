"""Security tests for JWT, rotation, reuse detection, concurrency, IDOR & rate limits."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient

from app.config import Settings
from app.core.constants import TOKEN_TYPE_ACCESS
from app.integrations.email import DevelopmentEmailProvider


async def _register(client: AsyncClient, email: str) -> dict[str, object]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPass123", "full_name": email.split("@")[0]},
    )
    assert resp.status_code == 201
    return resp.json()["data"]  # type: ignore[no-any-return]


async def test_invalid_and_expired_jwt_rejected(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Malformed and expired JWTs are rejected with 401."""
    reg = await _register(client, "jwtcheck@example.com")
    user_id = reg["user"]["id"]  # type: ignore[index]

    bad_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
    )
    assert bad_resp.status_code == 401

    now = datetime.now(UTC)
    expired_payload = {
        "sub": str(user_id),
        "type": TOKEN_TYPE_ACCESS,
        "iat": int((now - timedelta(hours=2)).timestamp()),
        "exp": int((now - timedelta(hours=1)).timestamp()),
    }
    expired_token = jwt.encode(
        expired_payload,
        test_settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=test_settings.JWT_ALGORITHM,
    )
    exp_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert exp_resp.status_code == 401
    assert exp_resp.json()["error"]["code"] == "token_expired"


async def test_refresh_token_rotation_and_reuse_detection(
    client: AsyncClient,
    dev_email_provider: DevelopmentEmailProvider,
) -> None:
    """Reusing a rotated refresh token revokes the entire token family and sends alert."""
    reg = await _register(client, "rotate@example.com")
    refresh_v1 = reg["tokens"]["refresh_token"]  # type: ignore[index]

    r1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_v1})
    assert r1.status_code == 200
    access_v2 = r1.json()["data"]["access_token"]
    refresh_v2 = r1.json()["data"]["refresh_token"]
    assert refresh_v2 != refresh_v1

    # Replay stolen refresh_v1 -> must fail and revoke family (including refresh_v2 & access_v2!)
    replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_v1})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "refresh_token_reused"

    # Subsequent attempt with refresh_v2 and access_v2 must both fail because family was revoked
    r2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_v2})
    assert r2.status_code == 401
    me_after = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_v2}"},
    )
    assert me_after.status_code == 401
    assert any(m.template_name == "security_alert" for m in dev_email_provider.outbox)


async def test_concurrent_refresh_requests_prevent_double_issuance(client: AsyncClient) -> None:
    """Concurrent refresh requests allow at most one winner and revoke on race."""
    reg = await _register(client, "concurrent@example.com")
    refresh_v1 = reg["tokens"]["refresh_token"]  # type: ignore[index]

    resp_a, resp_b = await asyncio.gather(
        client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_v1}),
        client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_v1}),
    )

    statuses = sorted([resp_a.status_code, resp_b.status_code])
    assert statuses == [200, 401]


async def test_cross_user_idor_isolation(client: AsyncClient) -> None:
    """User A cannot view or revoke User B's sessions or use User B's tokens on logout."""
    user_a = await _register(client, "usera@example.com")
    user_b = await _register(client, "userb@example.com")

    token_a = user_a["tokens"]["access_token"]  # type: ignore[index]
    session_b_id = user_b["tokens"]["session_id"]  # type: ignore[index]
    refresh_b = user_b["tokens"]["refresh_token"]  # type: ignore[index]
    token_b = user_b["tokens"]["access_token"]  # type: ignore[index]

    # User A cannot delete User B's session -> 404 (not leaked)
    del_other = await client.delete(
        f"/api/v1/users/sessions/{session_b_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert del_other.status_code == 404

    # User A cannot logout User B's refresh token -> 401
    cross_logout = await client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"refresh_token": refresh_b},
    )
    assert cross_logout.status_code == 401

    # User B's session must remain active
    me_b = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert me_b.status_code == 200

    # User A's session list only contains User A's session
    sessions_a = await client.get(
        "/api/v1/users/sessions",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert len(sessions_a.json()["data"]) == 1
    assert sessions_a.json()["data"][0]["id"] != session_b_id


async def test_rate_limiting_blocks_excessive_login_attempts(client: AsyncClient) -> None:
    """Exceeding auth_login rate limit returns HTTP 429."""
    await _register(client, "ratelimit@example.com")

    for i in range(10):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"email": f"nobody-{i}@example.com", "password": "BadPassword1"},
        )
        assert resp.status_code == 401

    blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": "ratelimit@example.com", "password": "StrongPass123"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limit_exceeded"


async def test_account_lockout_after_repeated_failed_logins(client: AsyncClient) -> None:
    """5 consecutive wrong passwords lock the account (423 Locked) even with valid password."""
    await _register(client, "lockout@example.com")

    for _ in range(5):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "lockout@example.com", "password": "WrongPassword1"},
        )
        assert resp.status_code == 401

    locked = await client.post(
        "/api/v1/auth/login",
        json={"email": "lockout@example.com", "password": "StrongPass123"},
    )
    assert locked.status_code == 423
    assert locked.json()["error"]["code"] == "account_locked"
    assert uuid.UUID(str(locked.json()["error"]["request_id"]))

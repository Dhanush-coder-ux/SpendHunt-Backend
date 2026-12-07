"""API tests for health probes, request tracing headers, and error formatting."""

from unittest.mock import AsyncMock, patch

from httpx import AsyncClient

from app.core.constants import CORRELATION_ID_HEADER, REQUEST_ID_HEADER


async def test_health_live_returns_ok_and_tracing_headers(client: AsyncClient) -> None:
    """Liveness probe responds 200 OK with security and request ID headers."""
    response = await client.get("/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "timestamp" in body
    assert REQUEST_ID_HEADER in response.headers
    assert CORRELATION_ID_HEADER in response.headers
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


async def test_versioned_health_live_endpoint(client: AsyncClient) -> None:
    """Versioned /api/v1/health/live returns 200 OK and preserves client X-Request-ID."""
    custom_req_id = "req-flutter-client-123"
    response = await client.get(
        "/api/v1/health/live",
        headers={REQUEST_ID_HEADER: custom_req_id},
    )
    assert response.status_code == 200
    assert response.headers[REQUEST_ID_HEADER] == custom_req_id


async def test_health_ready_returns_200_when_dependencies_up(client: AsyncClient) -> None:
    """Readiness probe returns 200 when both PostgreSQL and Redis probes succeed."""
    with (
        patch(
            "app.database.session.db_manager.check_connectivity",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "app.core.redis_client.redis_manager.check_connectivity",
            new=AsyncMock(return_value=True),
        ),
    ):
        response = await client.get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"] == {"database": "up", "redis": "up"}


async def test_health_ready_returns_503_when_dependency_down(client: AsyncClient) -> None:
    """Readiness probe returns 503 degraded without exposing credentials or hosts."""
    with (
        patch(
            "app.database.session.db_manager.check_connectivity",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "app.core.redis_client.redis_manager.check_connectivity",
            new=AsyncMock(return_value=False),
        ),
    ):
        response = await client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"] == {"database": "up", "redis": "down"}

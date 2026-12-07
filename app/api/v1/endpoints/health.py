"""Liveness and readiness health check endpoints."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.redis_client import redis_manager
from app.database.session import db_manager

router = APIRouter(tags=["Health"])


class LivenessResponse(BaseModel):
    """Lightweight liveness probe payload."""

    status: Literal["ok"] = "ok"
    timestamp: datetime


class ReadinessChecks(BaseModel):
    """Dependency readiness states without exposing infrastructure secrets or hosts."""

    database: Literal["up", "down"]
    redis: Literal["up", "down"]


class ReadinessResponse(BaseModel):
    """Readiness probe payload indicating whether dependencies are reachable."""

    status: Literal["ready", "degraded"]
    checks: ReadinessChecks
    timestamp: datetime


@router.get(
    "/health/live",
    response_model=LivenessResponse,
    summary="Liveness probe",
)
async def liveness_probe() -> LivenessResponse:
    """Confirm the API process is alive and responsive."""
    return LivenessResponse(status="ok", timestamp=datetime.now(UTC))


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse}},
    summary="Readiness probe",
)
async def readiness_probe() -> JSONResponse:
    """Verify PostgreSQL and Redis connectivity before accepting traffic."""
    db_ok = await db_manager.check_connectivity()
    redis_ok = await redis_manager.check_connectivity()

    is_ready = db_ok and redis_ok
    payload = ReadinessResponse(
        status="ready" if is_ready else "degraded",
        checks=ReadinessChecks(
            database="up" if db_ok else "down",
            redis="up" if redis_ok else "down",
        ),
        timestamp=datetime.now(UTC),
    )
    http_status = status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=http_status, content=payload.model_dump(mode="json"))

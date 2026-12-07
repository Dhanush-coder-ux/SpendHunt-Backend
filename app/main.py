"""FinPilot AI FastAPI application entrypoint."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry import trace
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider

from app.api.v1.endpoints.health import router as health_router
from app.api.v1.router import api_router
from app.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.core.middleware import RequestContextMiddleware
from app.core.redis_client import redis_manager
from app.core.responses import register_exception_handlers
from app.database.session import db_manager

logger = get_logger(__name__)


def _configure_opentelemetry(settings: Settings) -> None:
    """Initialize OpenTelemetry tracer provider cleanly."""
    if isinstance(trace.get_tracer_provider(), TracerProvider):
        return
    resource = Resource(attributes={SERVICE_NAME: settings.OTEL_SERVICE_NAME})
    provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(provider)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage startup and graceful shutdown for database and Redis pools."""
    settings = get_settings()
    configure_logging(level=settings.LOG_LEVEL, json_logs=settings.LOG_JSON)
    _configure_opentelemetry(settings)

    db_manager.init_engine()
    redis_manager.init_client()
    logger.info(
        "FinPilot AI backend starting",
        extra={"env": settings.APP_ENV, "api_prefix": settings.API_V1_PREFIX},
    )

    try:
        yield
    finally:
        logger.info("FinPilot AI backend shutting down")
        await redis_manager.close()
        await db_manager.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    cfg = settings or get_settings()

    application = FastAPI(
        title=cfg.APP_NAME,
        version="0.1.0",
        description="FinPilot AI Personal Finance & Multi-Agent Intelligence Backend",
        docs_url="/docs" if cfg.APP_ENV != "production" else None,
        redoc_url="/redoc" if cfg.APP_ENV != "production" else None,
        openapi_url="/openapi.json" if cfg.APP_ENV != "production" else None,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
    )
    application.add_middleware(RequestContextMiddleware)

    register_exception_handlers(application)

    # Root health probes for load balancers / Docker / Kubernetes
    application.include_router(health_router)
    # Versioned REST API
    application.include_router(api_router, prefix=cfg.API_V1_PREFIX)

    return application


app = create_app()

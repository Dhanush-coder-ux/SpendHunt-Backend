"""Shared pytest fixtures for FinPilot AI backend test suites."""

import time
from collections.abc import AsyncGenerator
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings
from app.core.rate_limiter import RateLimiter
from app.database.models import Base
from app.dependencies import (
    get_app_settings,
    get_db,
    get_email_service,
    get_rate_limiter,
    get_redis,
)
from app.integrations.email import DevelopmentEmailProvider, EmailService
from app.main import create_app


class FakeRedis:
    """Deterministic async in-memory Redis substitute for isolated CI tests."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._values: dict[str, str] = {}
        self._expiries: dict[str, float] = {}

    async def ping(self) -> bool:
        """Simulate Redis PING."""
        return True

    async def get(self, key: str) -> str | None:
        """Read string value respecting expiry."""
        now = time.monotonic()
        exp = self._expiries.get(key)
        if exp is not None and exp <= now:
            self._values.pop(key, None)
            self._counts.pop(key, None)
            self._expiries.pop(key, None)
            return None
        if key in self._counts:
            return str(self._counts[key])
        return self._values.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        """Store string value with optional TTL expiry."""
        self._values[key] = value
        if ex is not None:
            self._expiries[key] = time.monotonic() + ex
        return True

    async def incr(self, key: str) -> int:
        """Atomically increment counter respecting TTL expiry."""
        now = time.monotonic()
        exp = self._expiries.get(key)
        if exp is not None and exp <= now:
            self._counts.pop(key, None)
            self._expiries.pop(key, None)
        self._counts[key] = self._counts.get(key, 0) + 1
        return self._counts[key]

    async def expire(self, key: str, seconds: int) -> bool:
        """Attach TTL expiry to key."""
        self._expiries[key] = time.monotonic() + seconds
        return True

    async def aclose(self) -> None:
        """Close fake client."""
        return None


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Provide isolated test settings backed by a temporary SQLite file."""
    db_file = tmp_path / "finpilot_test.db"
    return Settings(
        APP_ENV="test",
        DEBUG=False,
        DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        REDIS_URL="redis://localhost:6379/15",
        JWT_SECRET_KEY="test-only-secret-key-with-more-than-thirty-two-bytes",
        DOCUMENTS_STORAGE_DIR=str(tmp_path / "documents"),
        REPORTS_STORAGE_DIR=str(tmp_path / "reports"),
        GEMINI_API_KEY="",
        OCR_PROVIDER="rapidocr",
        LOG_JSON=True,
    )


@pytest.fixture
def dev_email_provider() -> DevelopmentEmailProvider:
    """Provide in-memory DevelopmentEmailProvider for inspecting sent emails."""
    return DevelopmentEmailProvider()


@pytest.fixture
def fake_redis() -> FakeRedis:
    """Provide isolated per-test FakeRedis instance."""
    return FakeRedis()


@pytest.fixture
async def db_session_factory(
    test_settings: Settings,
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """Create isolated database schema and async session factory per test."""
    engine = create_async_engine(
        test_settings.DATABASE_URL,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_conn: object, _conn_record: object) -> None:
        cursor = dbapi_conn.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def client(
    test_settings: Settings,
    db_session_factory: async_sessionmaker[AsyncSession],
    dev_email_provider: DevelopmentEmailProvider,
    fake_redis: FakeRedis,
) -> AsyncGenerator[AsyncClient, None]:
    """Provide an HTTPX AsyncClient wired to isolated test DB, fake Redis, and dev email."""
    with (
        patch("app.database.session.db_manager.init_engine"),
        patch("app.database.session.db_manager.close", new=AsyncMock()),
        patch("app.core.redis_client.redis_manager.init_client"),
        patch("app.core.redis_client.redis_manager.close", new=AsyncMock()),
    ):
        app = create_app(test_settings)

        async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
            async with db_session_factory() as session:
                try:
                    yield session
                except Exception:
                    await session.rollback()
                    raise

        app.dependency_overrides[get_app_settings] = lambda: test_settings
        app.dependency_overrides[get_db] = _override_get_db
        app.dependency_overrides[get_email_service] = lambda: EmailService(
            provider=dev_email_provider
        )
        app.dependency_overrides[get_rate_limiter] = lambda: RateLimiter(
            fake_redis  # type: ignore[arg-type]
        )
        app.dependency_overrides[get_redis] = lambda: fake_redis

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            yield ac


def extract_token_from_email_body(body: str) -> str:
    """Extract the single-use verification or reset token line from email text body."""
    for line in body.splitlines():
        candidate = line.strip()
        if candidate and " " not in candidate and len(candidate) >= 32:
            return candidate
    raise AssertionError("No token found in email body.")


__all__ = ["Connection", "FakeRedis", "extract_token_from_email_body"]

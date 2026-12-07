"""Async SQLAlchemy engine, session factory, and health check helpers."""

from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class DatabaseManager:
    """Manages lifecycle of the async SQLAlchemy engine and session factory."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    def init_engine(self) -> AsyncEngine:
        """Create async engine with pooling if not already initialized."""
        if self._engine is None:
            url = self._settings.DATABASE_URL
            engine_kwargs: dict[str, object] = {
                "echo": self._settings.DATABASE_ECHO,
                "pool_pre_ping": True,
            }
            if not url.startswith("sqlite"):
                engine_kwargs["pool_size"] = self._settings.DATABASE_POOL_SIZE
                engine_kwargs["max_overflow"] = self._settings.DATABASE_MAX_OVERFLOW

            self._engine = create_async_engine(url, **engine_kwargs)
            self._session_factory = async_sessionmaker(
                bind=self._engine,
                class_=AsyncSession,
                expire_on_commit=False,
                autoflush=False,
            )
        return self._engine

    @property
    def engine(self) -> AsyncEngine:
        """Return initialized async engine."""
        return self.init_engine()

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        """Return initialized async session factory."""
        if self._session_factory is None:
            self.init_engine()
        assert self._session_factory is not None
        return self._session_factory

    async def get_session(self) -> AsyncGenerator[AsyncSession, None]:
        """Yield a scoped AsyncSession and roll back on unhandled exception."""
        async with self.session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    async def check_connectivity(self) -> bool:
        """Execute a lightweight SELECT 1 probe against PostgreSQL."""
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception as exc:
            logger.error("Database connectivity check failed", extra={"error": str(exc)})
            return False

    async def close(self) -> None:
        """Dispose engine connection pool cleanly on shutdown."""
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None


db_manager = DatabaseManager()

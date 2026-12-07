"""PostgreSQL-backed LangGraph checkpointer with tenant-isolated thread keys."""

import asyncio
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool, ConnectionPool

from app.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def build_thread_config(*, user_id: UUID, conversation_id: UUID) -> dict[str, Any]:
    """Build a strictly user-scoped LangGraph checkpoint thread configuration."""
    return {"configurable": {"thread_id": f"user:{user_id}:conv:{conversation_id}"}}


def _to_psycopg_conninfo(database_url: str) -> str:
    if database_url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + database_url[len("postgresql+asyncpg://") :]
    if database_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + database_url[len("postgresql+psycopg://") :]
    return database_url


class _ThreadedPostgresSaver(PostgresSaver):
    """Wraps sync PostgresSaver with asyncio.to_thread for Windows ProactorEventLoop."""

    def __init__(self, conn: Any) -> None:
        super().__init__(conn)
        self._async_lock = asyncio.Lock()

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        async with self._async_lock:
            return await asyncio.to_thread(self.get_tuple, config)

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        async with self._async_lock:
            return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        async with self._async_lock:
            await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        async with self._async_lock:
            rows = await asyncio.to_thread(
                lambda: list(self.list(config, filter=filter, before=before, limit=limit))
            )
        for row in rows:
            yield row


class LangGraphCheckpointerManager:
    """Provides Postgres checkpointing (AsyncPostgresSaver on POSIX, threaded on Windows)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._memory_fallback = MemorySaver()
        self._async_pool: AsyncConnectionPool[Any] | None = None
        self._sync_pool: ConnectionPool[Any] | None = None
        self._saver: Any | None = None
        self._pg_ready = False

    @asynccontextmanager
    async def checkpointer_context(self) -> AsyncIterator[Any]:
        """Yield initialized Postgres checkpointer (or MemorySaver on SQLite/test runs)."""
        url = self._settings.DATABASE_URL
        if url.startswith("sqlite"):
            yield self._memory_fallback
            return

        if not self._pg_ready:
            try:
                conninfo = _to_psycopg_conninfo(url)
                if sys.platform == "win32":
                    self._sync_pool = ConnectionPool(
                        conninfo=conninfo,
                        min_size=1,
                        max_size=5,
                        open=False,
                        kwargs={"autocommit": True, "prepare_threshold": 0},
                    )
                    await asyncio.to_thread(self._sync_pool.open, wait=True, timeout=5.0)
                    threaded = _ThreadedPostgresSaver(self._sync_pool)
                    await asyncio.to_thread(threaded.setup)
                    self._saver = threaded
                else:
                    self._async_pool = AsyncConnectionPool(
                        conninfo=conninfo,
                        min_size=1,
                        max_size=5,
                        open=False,
                        kwargs={"autocommit": True, "prepare_threshold": 0},
                    )
                    await self._async_pool.open(wait=True, timeout=5.0)
                    pg_saver = AsyncPostgresSaver(self._async_pool)
                    await pg_saver.setup()
                    self._saver = pg_saver
                self._pg_ready = True
            except Exception as exc:
                logger.warning(
                    "langgraph_pg_checkpointer_fallback",
                    extra={"error": str(exc)},
                )
                yield self._memory_fallback
                return

        yield self._saver

    async def close(self) -> None:
        if self._async_pool is not None:
            await self._async_pool.close()
            self._async_pool = None
        if self._sync_pool is not None:
            await asyncio.to_thread(self._sync_pool.close)
            self._sync_pool = None
        self._saver = None
        self._pg_ready = False

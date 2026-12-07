"""Safe Redis cache utilities with atomic per-user epoch invalidation for analytics."""

import json
from typing import Any
from uuid import UUID

from app.core.logging import get_logger
from app.core.redis_client import redis_manager

logger = get_logger(__name__)

_DEFAULT_TTL_SECONDS = 120


class AnalyticsCache:
    """Best-effort Redis JSON cache scoped strictly by user_id and invalidation epoch."""

    def __init__(self, redis_client: Any | None = None) -> None:
        self._redis = redis_client

    def _client(self) -> Any | None:
        if self._redis is not None:
            return self._redis
        return getattr(redis_manager, "_client", None)

    async def get_epoch(self, user_id: UUID) -> int:
        """Read user's monotonic cache epoch without failing if Redis is unavailable."""
        client = self._client()
        if client is None:
            return 1
        try:
            raw = await client.get(f"finpilot:analytics:epoch:{user_id}")
            return int(raw) if raw is not None else 1
        except Exception as exc:
            logger.debug("Analytics cache epoch lookup skipped", extra={"error": str(exc)})
            return 1

    async def get_json(self, *, user_id: UUID, namespace: str, key_suffix: str) -> Any | None:
        """Fetch cached JSON payload scoped strictly to user_id and current epoch."""
        client = self._client()
        if client is None:
            return None
        try:
            epoch = await self.get_epoch(user_id)
            cache_key = f"finpilot:analytics:v1:{user_id}:e{epoch}:{namespace}:{key_suffix}"
            raw = await client.get(cache_key)
            if raw is None:
                return None
            return json.loads(raw)
        except Exception as exc:
            logger.debug("Analytics cache read skipped", extra={"error": str(exc)})
            return None

    async def set_json(
        self,
        *,
        user_id: UUID,
        namespace: str,
        key_suffix: str,
        payload: Any,
        ttl_seconds: int = _DEFAULT_TTL_SECONDS,
    ) -> None:
        """Store JSON-serializable payload scoped strictly to user_id and current epoch."""
        client = self._client()
        if client is None:
            return
        try:
            epoch = await self.get_epoch(user_id)
            cache_key = f"finpilot:analytics:v1:{user_id}:e{epoch}:{namespace}:{key_suffix}"
            await client.set(cache_key, json.dumps(payload, default=str), ex=ttl_seconds)
        except Exception as exc:
            logger.debug("Analytics cache write skipped", extra={"error": str(exc)})

    async def invalidate_user(self, user_id: UUID) -> None:
        """Atomically advance user's cache epoch to invalidate all prior analytics entries."""
        client = self._client()
        if client is None:
            return
        try:
            epoch_key = f"finpilot:analytics:epoch:{user_id}"
            await client.incr(epoch_key)
            await client.expire(epoch_key, 86400)
        except Exception as exc:
            logger.debug("Analytics cache invalidation skipped", extra={"error": str(exc)})


async def invalidate_analytics_for_user(user_id: UUID) -> None:
    """Convenience best-effort cache invalidator invoked after financial mutations."""
    await AnalyticsCache().invalidate_user(user_id)

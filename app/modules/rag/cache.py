"""Redis epoch cache invalidation & query cache helper for RAG retrieval."""

import hashlib
import json
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from app.core.logging import get_logger

logger = get_logger(__name__)

_SHARED_EPOCH_KEY = "rag:epoch:shared"
_USER_EPOCH_FMT = "rag:epoch:user:{user_id}"


class RAGCacheService:
    """Versioned-epoch Redis cache ensuring instant invalidation on document mutations."""

    def __init__(self, redis_client: Redis | None, ttl_seconds: int = 300) -> None:
        self._redis = redis_client
        self._ttl = ttl_seconds

    async def get_epoch(self, *, user_id: UUID | None) -> tuple[int, int]:
        """Fetch `(shared_epoch, user_epoch)` cleanly, tolerating disabled/mocked Redis."""
        if self._redis is None or self._ttl <= 0:
            return 1, 1
        try:
            s_val = (
                await self._redis.get(_SHARED_EPOCH_KEY) if hasattr(self._redis, "get") else None
            )
            u_val = (
                await self._redis.get(_USER_EPOCH_FMT.format(user_id=user_id))
                if user_id and hasattr(self._redis, "get")
                else None
            )
            return int(s_val or 1), int(u_val or 1)
        except Exception:
            return 1, 1

    async def bump_shared_epoch(self) -> None:
        """Invalidate all cached shared-knowledge RAG queries atomically."""
        if self._redis is None or not hasattr(self._redis, "incr"):
            return
        try:
            await self._redis.incr(_SHARED_EPOCH_KEY)
        except Exception as exc:
            logger.debug("rag_cache_bump_shared_skipped", extra={"error": type(exc).__name__})

    async def bump_user_epoch(self, user_id: UUID) -> None:
        """Invalidate cached private/combined RAG queries for one user."""
        if self._redis is None or not hasattr(self._redis, "incr"):
            return
        try:
            await self._redis.incr(_USER_EPOCH_FMT.format(user_id=user_id))
        except Exception as exc:
            logger.debug("rag_cache_bump_user_skipped", extra={"error": type(exc).__name__})

    @staticmethod
    def build_key(
        *,
        user_id: UUID | None,
        scope: str,
        query: str,
        filters: dict[str, Any],
        shared_epoch: int,
        user_epoch: int,
    ) -> str:
        """Build collision-resistant cache key bound strictly to user_id and epochs."""
        raw = json.dumps(
            {
                "u": str(user_id or "anon"),
                "s": scope,
                "q": query.strip().lower(),
                "f": filters,
                "se": shared_epoch,
                "ue": user_epoch,
            },
            sort_keys=True,
            default=str,
        )
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
        return f"rag:query:{digest}"

    async def get_json(self, key: str) -> dict[str, Any] | None:
        """Read cached JSON payload if available."""
        if self._redis is None or self._ttl <= 0 or not hasattr(self._redis, "get"):
            return None
        try:
            raw = await self._redis.get(key)
            if not raw:
                return None
            decoded = json.loads(raw)
            return decoded if isinstance(decoded, dict) else None
        except Exception:
            return None

    async def set_json(self, key: str, payload: dict[str, Any]) -> None:
        """Write JSON payload with configured TTL."""
        if self._redis is None or self._ttl <= 0 or not hasattr(self._redis, "set"):
            return
        try:
            await self._redis.set(key, json.dumps(payload, default=str), ex=self._ttl)
        except Exception as exc:
            logger.debug("rag_cache_set_skipped", extra={"error": type(exc).__name__})

"""Redis epoch cache helper for M8 recommendations, intelligence & simulations."""

import hashlib
import json
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from app.core.logging import get_logger

logger = get_logger(__name__)

_M8_EPOCH_FMT = "m8:epoch:user:{user_id}"


class IntelligenceCacheService:
    """User-scoped epoch cache for M8 intelligence overview & active recommendations."""

    def __init__(self, redis_client: Redis | None, ttl_seconds: int = 300) -> None:
        self._redis = redis_client
        self._ttl = ttl_seconds

    async def get_user_epoch(self, user_id: UUID) -> int:
        if self._redis is None or self._ttl <= 0 or not hasattr(self._redis, "get"):
            return 1
        try:
            raw = await self._redis.get(_M8_EPOCH_FMT.format(user_id=user_id))
            return int(raw or 1)
        except Exception:
            return 1

    async def bump_user_epoch(self, user_id: UUID) -> None:
        if self._redis is None or not hasattr(self._redis, "incr"):
            return
        try:
            await self._redis.incr(_M8_EPOCH_FMT.format(user_id=user_id))
        except Exception as exc:
            logger.debug("m8_cache_bump_skipped", extra={"error": type(exc).__name__})

    @staticmethod
    def build_key(*, user_id: UUID, scope: str, currency: str, epoch: int) -> str:
        digest = hashlib.sha256(
            f"{user_id}:{scope}:{currency.upper()}:{epoch}".encode()
        ).hexdigest()[:24]
        return f"m8:{scope}:{digest}"

    async def get_json(self, key: str) -> dict[str, Any] | None:
        if self._redis is None or self._ttl <= 0 or not hasattr(self._redis, "get"):
            return None
        try:
            raw = await self._redis.get(key)
            if not raw:
                return None
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    async def set_json(self, key: str, payload: dict[str, Any]) -> None:
        if self._redis is None or self._ttl <= 0 or not hasattr(self._redis, "set"):
            return
        try:
            await self._redis.set(key, json.dumps(payload, default=str), ex=self._ttl)
        except Exception as exc:
            logger.debug("m8_cache_set_skipped", extra={"error": type(exc).__name__})

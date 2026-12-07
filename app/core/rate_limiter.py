"""Redis-backed rate limiting foundation."""

from redis.asyncio import Redis

from app.core.exceptions import RateLimitExceededError


class RateLimiter:
    """Fixed-window atomic Redis rate limiter."""

    def __init__(self, redis_client: Redis) -> None:
        self._redis = redis_client

    async def check_rate_limit(
        self,
        *,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> None:
        """Increment counter and raise RateLimitExceededError if threshold exceeded."""
        namespaced_key = f"finpilot:rl:{key}"
        current = await self._redis.incr(namespaced_key)
        if current == 1:
            await self._redis.expire(namespaced_key, window_seconds)
        if current > limit:
            raise RateLimitExceededError(
                f"Rate limit exceeded ({limit} requests per {window_seconds}s)."
            )

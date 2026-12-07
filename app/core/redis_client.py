"""Redis client lifecycle management and connectivity probes."""

from redis.asyncio import ConnectionPool, Redis

from app.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class RedisManager:
    """Manages async Redis connection pool and health checks."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._pool: ConnectionPool | None = None
        self._client: Redis | None = None

    def init_client(self) -> Redis:
        """Create async Redis pool and client if not already initialized."""
        if self._client is None:
            self._pool = ConnectionPool.from_url(
                self._settings.REDIS_URL,
                decode_responses=True,
                max_connections=50,
                socket_connect_timeout=5,
                socket_timeout=5,
            )
            self._client = Redis(connection_pool=self._pool)
        return self._client

    @property
    def client(self) -> Redis:
        """Return initialized async Redis client."""
        return self.init_client()

    async def check_connectivity(self) -> bool:
        """Ping Redis server to verify connectivity."""
        try:
            pong = await self.client.ping()
            return bool(pong)
        except Exception as exc:
            logger.error("Redis connectivity check failed", extra={"error": str(exc)})
            return False

    async def close(self) -> None:
        """Close Redis client and connection pool cleanly."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._pool is not None:
            await self._pool.disconnect()
            self._pool = None


redis_manager = RedisManager()

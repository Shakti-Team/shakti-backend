"""
Async Redis Client Management
Handles connection pooling, lifecycle management, and health checks.
"""
import logging
from typing import Optional, Any
from app.config import settings

logger = logging.getLogger(__name__)

try:
    # pyrefly: ignore [missing-import]
    from redis.asyncio import Redis, ConnectionPool
    _REDIS_AVAILABLE = True
except ImportError:
    Redis = None  # type: ignore
    ConnectionPool = None  # type: ignore
    from_url = None  # type: ignore
    _REDIS_AVAILABLE = False
    logger.info("ℹ️ redis-py not installed; Redis caching will operate in graceful bypassed mode.")

_redis_client: Optional[Any] = None
_connection_pool: Optional[Any] = None


async def init_redis() -> Optional[Redis]:
    """
    Initializes the asynchronous Redis connection pool.
    Gracefully handles unavailability so the app can start without Redis.
    """
    global _redis_client, _connection_pool

    if not _REDIS_AVAILABLE or not settings.REDIS_ENABLED:
        logger.info("ℹ️ Redis caching is unavailable or explicitly disabled in settings.")
        return None

    redis_url = (settings.REDIS_URL or "").strip()
    if not redis_url:
        logger.info("ℹ️ REDIS_URL not configured; Redis caching bypassed in direct DB mode.")
        return None

    try:
        import asyncio
        _connection_pool = ConnectionPool.from_url(
            redis_url,
            max_connections=20,
            socket_timeout=settings.REDIS_SOCKET_TIMEOUT,
            socket_connect_timeout=settings.REDIS_SOCKET_TIMEOUT,
            decode_responses=True,
        )
        _redis_client = Redis(connection_pool=_connection_pool)
        # Test connection with a fast ping with timeout
        await asyncio.wait_for(_redis_client.ping(), timeout=min(2.0, settings.REDIS_SOCKET_TIMEOUT))
        logger.info(f"⚡ [REDIS] Connected successfully to Redis at {redis_url.split('@')[-1]}")
        return _redis_client
    except Exception as e:
        logger.warning(
            f"⚠️ [REDIS] Connection unavailable ({e}). Continuing with direct Database mode (Graceful Degradation active)."
        )
        _redis_client = None
        return None


async def close_redis() -> None:
    """Closes the Redis client and connection pool during application shutdown."""
    global _redis_client, _connection_pool
    if _redis_client:
        try:
            await _redis_client.aclose()
            logger.info("🔌 [REDIS] Connection pool closed.")
        except Exception as e:
            logger.warning(f"Error closing Redis connection: {e}")
        finally:
            _redis_client = None
            _connection_pool = None


def get_redis_client() -> Optional[Redis]:
    """Returns the active global async Redis client instance if connected, else None."""
    return _redis_client


async def is_redis_healthy() -> bool:
    """Fast health check for Redis."""
    if _redis_client is None:
        return False
    try:
        res = await _redis_client.ping()
        return bool(res)
    except Exception:
        return False

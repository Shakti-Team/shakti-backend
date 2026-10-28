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
            max_connections=getattr(settings, "REDIS_MAX_CONNECTIONS", 25),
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


# ─────────────────────────────────────────────────────────────────────────────
# Phase C: Distributed Realtime Presence & Rate Limiting (Redis + Degradation)
# ─────────────────────────────────────────────────────────────────────────────

from typing import Set, Dict, List
_local_presence: Dict[str, Set[str]] = {}
_local_rate_limits: Dict[str, List[float]] = {}


async def set_user_online(user_id: str, aliases: Optional[list] = None, sid: Optional[str] = None, ttl_seconds: int = 120) -> None:
    """
    Marks user and all their aliases as online in distributed Redis with an expiring lease.
    Also updates local fallback memory so single-process or degraded mode behaves correctly.
    """
    all_keys = set(aliases or [])
    if user_id:
        all_keys.add(str(user_id))

    for k in all_keys:
        if k not in _local_presence:
            _local_presence[k] = set()
        if sid:
            _local_presence[k].add(sid)
        else:
            _local_presence[k].add("active")

    if _redis_client:
        try:
            pipe = _redis_client.pipeline()
            for k in all_keys:
                pipe.set(f"presence:{k}", "1", ex=ttl_seconds)
                if sid:
                    pipe.sadd(f"presence:sessions:{k}", sid)
                    pipe.expire(f"presence:sessions:{k}", ttl_seconds)
            await pipe.execute()
        except Exception as e:
            logger.debug(f"Redis set_user_online warning: {e}")


async def set_user_offline(user_id: str, aliases: Optional[list] = None, sid: Optional[str] = None) -> None:
    """
    Removes user or specific sid from online presence in Redis and local memory.
    """
    all_keys = set(aliases or [])
    if user_id:
        all_keys.add(str(user_id))

    for k in all_keys:
        if k in _local_presence:
            if sid:
                _local_presence[k].discard(sid)
            if not _local_presence[k] or not sid:
                _local_presence.pop(k, None)

    if _redis_client:
        try:
            for k in all_keys:
                if sid:
                    await _redis_client.srem(f"presence:sessions:{k}", sid)
                    active_cnt = await _redis_client.scard(f"presence:sessions:{k}")
                    if active_cnt == 0:
                        await _redis_client.delete(f"presence:{k}", f"presence:sessions:{k}")
                else:
                    await _redis_client.delete(f"presence:{k}", f"presence:sessions:{k}")
        except Exception as e:
            logger.debug(f"Redis set_user_offline warning: {e}")


async def is_user_online_distributed(user_id: str) -> bool:
    """
    Checks whether a user is online across any backend instance using Redis.
    Falls back gracefully to local memory presence if Redis is degraded or offline.
    """
    if not user_id:
        return False
    if _redis_client:
        try:
            res = await _redis_client.exists(f"presence:{user_id}")
            if res:
                return True
        except Exception as e:
            logger.debug(f"Redis is_user_online_distributed check failed ({e}); falling back to local memory.")

    return user_id in _local_presence and len(_local_presence[user_id]) > 0


def is_user_online_local_sync(user_id: str) -> bool:
    """Synchronous presence check against local memory."""
    if not user_id:
        return False
    return user_id in _local_presence and len(_local_presence[user_id]) > 0


async def check_chat_rate_limit(user_id: str, limit: int = 25, window_seconds: int = 10) -> bool:
    """
    Enforces per-user chat rate limiting across instances using Redis sliding counter.
    Falls back to bounded in-memory sliding window when Redis is degraded.
    Returns True if permitted, False if limit exceeded.
    """
    if not user_id:
        return True

    if _redis_client:
        try:
            key = f"rate:chat:{user_id}"
            count = await _redis_client.incr(key)
            if count == 1:
                await _redis_client.expire(key, window_seconds)
            return count <= limit
        except Exception as e:
            logger.debug(f"Redis rate limiting warning ({e}); checking local in-memory fallback.")

    import time
    now = time.time()
    timestamps = _local_rate_limits.setdefault(user_id, [])
    # Prune expired timestamps
    _local_rate_limits[user_id] = [t for t in timestamps if now - t < window_seconds]
    if len(_local_rate_limits[user_id]) >= limit:
        return False
    _local_rate_limits[user_id].append(now)
    # Bounded registry cleanup
    if len(_local_rate_limits) > 5000:
        for k in list(_local_rate_limits.keys())[:1000]:
            if not _local_rate_limits[k] or now - _local_rate_limits[k][-1] > window_seconds:
                _local_rate_limits.pop(k, None)
    return True


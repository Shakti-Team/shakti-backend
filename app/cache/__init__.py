"""
Shakti Redis Caching Layer
High-performance caching abstraction with graceful degradation for PostgreSQL + FastAPI backend.
"""
from app.cache.cache_service import cache_service
from app.cache.redis_client import init_redis, close_redis, get_redis_client, is_redis_healthy
from app.cache.cache_keys import CacheKeys

__all__ = ["cache_service", "init_redis", "close_redis", "get_redis_client", "is_redis_healthy", "CacheKeys"]

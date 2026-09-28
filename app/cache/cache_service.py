"""
Production-Ready Cache Service for SHAKTI
Provides resilient get, set, delete, and pattern invalidation with automatic JSON serialization.
Guarantees graceful degradation if Redis is unavailable or times out.
"""
import json
import logging
from uuid import UUID
from datetime import datetime, date
from decimal import Decimal
from typing import Any, Optional, Union
from pydantic import BaseModel

from app.cache.redis_client import get_redis_client
from app.config import settings

logger = logging.getLogger(__name__)


class CacheJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder handling datetimes, UUIDs, decimals, and Pydantic models."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        if isinstance(obj, UUID):
            return str(obj)
        if isinstance(obj, Decimal):
            return float(obj)
        if isinstance(obj, BaseModel):
            return obj.model_dump()
        if hasattr(obj, "to_dict") and callable(obj.to_dict):
            return obj.to_dict()
        return super().default(obj)


class CacheService:
    """High-level caching abstraction over async Redis client."""

    def __init__(self):
        self._default_ttl = settings.CACHE_TTL_DEFAULT

    def _serialize(self, data: Any) -> Optional[str]:
        try:
            return json.dumps(data, cls=CacheJSONEncoder, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"⚠️ [CACHE SERIALIZATION ERROR] Failed to serialize object: {e}")
            return None

    def _deserialize(self, raw: str) -> Optional[Any]:
        try:
            return json.loads(raw)
        except Exception as e:
            logger.warning(f"⚠️ [CACHE DESERIALIZATION ERROR] Malformed cache entry: {e}")
            return None

    async def get(self, key: str) -> Optional[Any]:
        """
        Retrieves a cached value by key.
        Returns deserialized JSON data on HIT, or None on MISS / Redis error.
        """
        client = get_redis_client()
        if client is None:
            return None

        try:
            raw = await client.get(key)
            if raw is not None:
                logger.info(f"⚡ [CACHE HIT] key={key}")
                return self._deserialize(raw)
            else:
                logger.debug(f"💨 [CACHE MISS] key={key}")
                return None
        except Exception as e:
            logger.warning(f"⚠️ [CACHE GET ERROR] key={key} error={e}. Falling back to DB.")
            return None

    async def set(
        self,
        key: str,
        value: Any,
        ttl: Optional[int] = None,
    ) -> bool:
        """
        Stores data in cache with TTL.
        Returns True on success, False on failure.
        """
        client = get_redis_client()
        if client is None or value is None:
            return False

        serialized = self._serialize(value)
        if serialized is None:
            return False

        effective_ttl = ttl if ttl is not None else self._default_ttl

        try:
            if effective_ttl > 0:
                await client.set(key, serialized, ex=effective_ttl)
            else:
                await client.set(key, serialized)
            logger.info(f"💾 [CACHE SET] key={key} ttl={effective_ttl}s")
            return True
        except Exception as e:
            logger.warning(f"⚠️ [CACHE SET ERROR] key={key} error={e}. Continuing without caching.")
            return False

    async def delete(self, key: str) -> bool:
        """Deletes a specific key from cache."""
        client = get_redis_client()
        if client is None:
            return False

        try:
            res = await client.delete(key)
            logger.info(f"🗑️ [CACHE DELETE] key={key} deleted={res > 0}")
            return res > 0
        except Exception as e:
            logger.warning(f"⚠️ [CACHE DELETE ERROR] key={key} error={e}")
            return False

    async def delete_pattern(self, pattern: str) -> int:
        """
        Deletes all keys matching a safe glob pattern using non-blocking SCAN.
        Never blocks the Redis single-threaded event loop.
        """
        client = get_redis_client()
        if client is None:
            return 0

        count = 0
        try:
            cursor = 0
            matching_keys = []
            while True:
                cursor, keys = await client.scan(cursor=cursor, match=pattern, count=100)
                if keys:
                    matching_keys.extend(keys)
                if cursor == 0:
                    break

            if matching_keys:
                count = await client.delete(*matching_keys)
                logger.info(f"🗑️ [CACHE INVALIDATE] pattern={pattern} purged_keys_count={count}")
            return count
        except Exception as e:
            logger.warning(f"⚠️ [CACHE INVALIDATE ERROR] pattern={pattern} error={e}")
            return 0

    async def exists(self, key: str) -> bool:
        """Checks if key exists in cache."""
        client = get_redis_client()
        if client is None:
            return False

        try:
            return bool(await client.exists(key))
        except Exception:
            return False


# Global singleton instance
cache_service = CacheService()

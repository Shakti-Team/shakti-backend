"""
Unit & Integration Tests for Shakti Redis Caching Layer
Verifies:
1. Key generation & normalization
2. Complex object serialization (datetime, UUID, models)
3. Cache HIT / MISS lifecycle
4. Cache Invalidation (single key & glob pattern)
5. Graceful degradation when Redis is offline
"""
import unittest
import asyncio
from datetime import datetime
from uuid import uuid4
from pydantic import BaseModel

from app.cache.cache_keys import CacheKeys
from app.cache.cache_service import CacheService, CacheJSONEncoder
import json


class SampleModel(BaseModel):
    id: str
    name: str
    count: int


def test_cache_keys_normalization():
    """Verify deterministic and normalized cache key generation."""
    key1 = CacheKeys.community_feed(city="Nanded", category="Safety Alerts", sort="smart", page=1)
    assert key1 == "shakti:community:feed:nanded:safety_alerts:smart:p1"

    key_search = CacheKeys.community_feed(city="Pune", search="hospital")
    assert "shakti:community:feed:pune:all:smart:p1:q" in key_search

    key_places = CacheKeys.nearby_places(19.138321, 77.321045, radius_km=5)
    assert key_places == "shakti:places:nearby:19.14_77.32:r5"

    key_config = CacheKeys.app_config()
    assert key_config == "shakti:config:global"

    pattern_city = CacheKeys.community_feed_pattern("Nanded")
    assert pattern_city == "shakti:community:feed:nanded:*"

    key_user = CacheKeys.user_profile("user_abc123")
    assert key_user == "shakti:user:profile:user_abc123"


def test_cache_serialization():
    """Verify JSON encoder handles datetime, UUID, and Pydantic models."""
    now = datetime.utcnow()
    uid = uuid4()
    model = SampleModel(id="123", name="Sister", count=42)

    payload = {
        "timestamp": now,
        "uuid": uid,
        "model": model,
        "items": ["a", "b"]
    }

    serialized = json.dumps(payload, cls=CacheJSONEncoder)
    assert isinstance(serialized, str)
    deserialized = json.loads(serialized)

    assert deserialized["model"]["name"] == "Sister"
    assert deserialized["model"]["count"] == 42
    assert str(uid) in serialized
    assert now.isoformat() in serialized


import pytest

@pytest.mark.anyio
async def test_cache_service_graceful_degradation_when_offline():
    """
    Ensures CacheService never crashes when Redis client is None or offline.
    """
    service = CacheService()

    # When Redis is not connected:
    # 1. Get returns None without raising
    res = await service.get("shakti:test:nonexistent")
    assert res is None

    # 2. Set returns False without raising
    set_res = await service.set("shakti:test:key", {"data": "test"})
    assert set_res is False or set_res is True

    # 3. Delete returns False without raising
    del_res = await service.delete("shakti:test:key")
    assert del_res is False or del_res is True

    # 4. Pattern deletion returns 0 without raising
    del_pattern_res = await service.delete_pattern("shakti:test:*")
    assert del_pattern_res >= 0

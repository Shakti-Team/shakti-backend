"""
Production Rate Limiting Service for SHAKTI.
Provides Redis-backed sliding window rate limiting with thread-safe in-memory fallback.
Guarantees resilient abuse prevention without blocking legitimate emergency traffic.
"""
import time
import asyncio
import logging
from collections import defaultdict
from typing import Optional, Dict, List
from fastapi import HTTPException, status

from app.cache.redis_client import get_redis_client

logger = logging.getLogger(__name__)

# Thread-safe in-memory sliding window fallback
_memory_windows: Dict[str, List[float]] = defaultdict(list)
_memory_lock = asyncio.Lock()


class RateLimitExceeded(HTTPException):
    def __init__(self, detail: str, retry_after: int):
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(retry_after)},
        )


async def check_rate_limit(
    key: str,
    max_requests: int,
    window_seconds: int,
    action_name: str = "request",
) -> None:
    """
    Checks and enforces a sliding-window rate limit.
    Attempts to use Redis zset first. Falls back to in-memory window if Redis is offline.
    """
    now = time.time()
    cutoff = now - window_seconds
    redis = get_redis_client()

    if redis is not None:
        try:
            redis_key = f"rate_limit:{key}"
            pipe = redis.pipeline()
            # Remove timestamps outside current window
            pipe.zremrangebyscore(redis_key, 0, cutoff)
            # Count remaining timestamps in window
            pipe.zcard(redis_key)
            # Add current timestamp
            pipe.zadd(redis_key, {str(now): now})
            # Set TTL on the key to automatically clean up
            pipe.expire(redis_key, window_seconds + 5)
            results = await pipe.execute()

            current_count = results[1]
            if current_count >= max_requests:
                logger.warning(
                    f"⚠️ [RATE LIMIT] Exceeded for key '{key}' ({current_count}/{max_requests} in {window_seconds}s)"
                )
                raise RateLimitExceeded(
                    detail=f"Rate limit exceeded for {action_name}. Maximum {max_requests} allowed per {window_seconds}s.",
                    retry_after=window_seconds,
                )
            return
        except RateLimitExceeded:
            raise
        except Exception as e:
            logger.warning(f"⚠️ [RATE LIMIT REDIS ERROR] Falling back to memory: {e}")

    # In-memory sliding window fallback
    async with _memory_lock:
        timestamps = _memory_windows[key]
        # Prune old timestamps
        _memory_windows[key] = [t for t in timestamps if t > cutoff]
        if len(_memory_windows[key]) >= max_requests:
            logger.warning(
                f"⚠️ [RATE LIMIT MEMORY] Exceeded for key '{key}' ({len(_memory_windows[key])}/{max_requests} in {window_seconds}s)"
            )
            raise RateLimitExceeded(
                detail=f"Rate limit exceeded for {action_name}. Maximum {max_requests} allowed per {window_seconds}s.",
                retry_after=window_seconds,
            )
        _memory_windows[key].append(now)


# Predefined rate limit helpers
async def rate_limit_sos(user_id: str) -> None:
    """
    SOS abuse control: allows up to 5 SOS requests per 60 seconds per user.
    Permits genuine emergency re-triggers and outbox retries while preventing runaway loops/DoS.
    """
    await check_rate_limit(
        key=f"sos:{user_id}",
        max_requests=5,
        window_seconds=60,
        action_name="SOS alert",
    )


async def rate_limit_documents(user_id: str) -> None:
    """
    Document processing limit: max 10 requests per 60 seconds per user.
    Protects against OCR/PyMuPDF CPU exhaustion and vision API quota drainage.
    """
    await check_rate_limit(
        key=f"docs:{user_id}",
        max_requests=10,
        window_seconds=60,
        action_name="document processing",
    )


async def rate_limit_chatbot(user_id: str) -> None:
    """
    Chatbot limit: max 20 messages per 60 seconds per user.
    Protects against LLM prompt flooding.
    """
    await check_rate_limit(
        key=f"chatbot:{user_id}",
        max_requests=20,
        window_seconds=60,
        action_name="chatbot query",
    )


async def rate_limit_voice_connection(user_id: str) -> None:
    """
    Voice Assistant WebSocket limit: max 5 new connections per 60 seconds per user.
    """
    await check_rate_limit(
        key=f"voice_ws:{user_id}",
        max_requests=5,
        window_seconds=60,
        action_name="voice assistant connection",
    )


async def rate_limit_voice_tts(user_id: str) -> None:
    """
    Voice TTS limit: max 15 requests per 60 seconds per user.
    Prevents compute exhaustion and API quota depletion.
    """
    await check_rate_limit(
        key=f"voice_tts:{user_id}",
        max_requests=15,
        window_seconds=60,
        action_name="text-to-speech synthesis",
    )


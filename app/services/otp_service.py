"""Redis-backed, single-use OTP challenges with an explicit development fallback."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
import time
from dataclasses import dataclass

from fastapi import HTTPException, status

from app.cache.redis_client import get_redis_client
from app.config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OtpIssue:
    code: str
    expires_in: int


class OtpService:
    """OTP challenges are keyed by a keyed phone digest, never raw phone numbers."""

    def __init__(self) -> None:
        self._development_store: dict[str, dict[str, object]] = {}
        self._lock = asyncio.Lock()

    def _secret(self) -> bytes:
        secret = settings.OTP_HASH_SECRET.strip()
        if settings.is_production and not secret:
            raise HTTPException(status_code=503, detail="Authentication service is not configured")
        return (secret or "shakti-development-only-otp-secret").encode()

    def _identity(self, phone: str) -> str:
        return hmac.new(self._secret(), phone.encode(), hashlib.sha256).hexdigest()

    def _code_digest(self, code: str) -> str:
        return hmac.new(self._secret(), code.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _keys(identity: str, ip: str) -> tuple[str, str, str, str]:
        return (
            f"shakti:otp:challenge:{identity}",
            f"shakti:otp:cooldown:{identity}",
            f"shakti:otp:phone-window:{identity}",
            f"shakti:otp:ip-window:{hashlib.sha256(ip.encode()).hexdigest()}",
        )

    async def issue(self, phone: str, ip: str) -> OtpIssue:
        identity = self._identity(phone)
        challenge_key, cooldown_key, phone_window_key, ip_window_key = self._keys(identity, ip)
        code = f"{secrets.randbelow(900000) + 100000}"
        record = {"digest": self._code_digest(code), "attempts": "0"}
        client = get_redis_client()
        if client is not None:
            try:
                if await client.exists(cooldown_key):
                    raise HTTPException(status_code=429, detail="Please wait before requesting another code")
                for key in (phone_window_key, ip_window_key):
                    count = await client.incr(key)
                    if count == 1:
                        await client.expire(key, settings.OTP_REQUEST_WINDOW_SECONDS)
                    if count > settings.OTP_MAX_REQUESTS_PER_WINDOW:
                        raise HTTPException(status_code=429, detail="Too many code requests. Please try again later")
                await client.hset(challenge_key, mapping=record)
                await client.expire(challenge_key, settings.OTP_TTL_SECONDS)
                await client.set(cooldown_key, "1", ex=settings.OTP_RESEND_COOLDOWN_SECONDS)
                return OtpIssue(code=code, expires_in=settings.OTP_TTL_SECONDS)
            except HTTPException:
                raise
            except Exception as exc:
                logger.warning("OTP Redis issue failed: %s", type(exc).__name__)
        if settings.is_production or settings.REDIS_REQUIRED_FOR_OTP:
            raise HTTPException(status_code=503, detail="Authentication service is temporarily unavailable")
        return await self._issue_development(identity, code)

    async def _issue_development(self, identity: str, code: str) -> OtpIssue:
        now = time.monotonic()
        async with self._lock:
            previous = self._development_store.get(identity, {})
            if float(previous.get("cooldown_until", 0)) > now:
                raise HTTPException(status_code=429, detail="Please wait before requesting another code")
            requests = [t for t in previous.get("requests", []) if now - float(t) < settings.OTP_REQUEST_WINDOW_SECONDS]
            if len(requests) >= settings.OTP_MAX_REQUESTS_PER_WINDOW:
                raise HTTPException(status_code=429, detail="Too many code requests. Please try again later")
            requests.append(now)
            self._development_store[identity] = {
                "digest": self._code_digest(code), "attempts": 0, "expires_at": now + settings.OTP_TTL_SECONDS,
                "cooldown_until": now + settings.OTP_RESEND_COOLDOWN_SECONDS, "requests": requests,
            }
        return OtpIssue(code=code, expires_in=settings.OTP_TTL_SECONDS)

    async def verify_and_consume(self, phone: str, code: str, ip: str) -> bool:
        identity = self._identity(phone)
        challenge_key, _, _, _ = self._keys(identity, ip)
        client = get_redis_client()
        digest = self._code_digest(code)
        if client is not None:
            # Redis executes this script atomically, so only one concurrent verification can consume a code.
            script = """
            local stored = redis.call('HGET', KEYS[1], 'digest')
            if not stored then return -1 end
            if stored == ARGV[1] then redis.call('DEL', KEYS[1]); return 1 end
            local attempts = redis.call('HINCRBY', KEYS[1], 'attempts', 1)
            if attempts >= tonumber(ARGV[2]) then redis.call('DEL', KEYS[1]); return -2 end
            return 0
            """
            try:
                result = int(await client.eval(script, 1, challenge_key, digest, settings.OTP_MAX_ATTEMPTS))
                if result == 1:
                    return True
                if result == -2:
                    raise HTTPException(status_code=429, detail="Too many invalid attempts. Request a new code")
                return False
            except HTTPException:
                raise
            except Exception as exc:
                logger.warning("OTP Redis verification failed: %s", type(exc).__name__)
        if settings.is_production or settings.REDIS_REQUIRED_FOR_OTP:
            raise HTTPException(status_code=503, detail="Authentication service is temporarily unavailable")
        async with self._lock:
            record = self._development_store.get(identity)
            if not record or float(record["expires_at"]) <= time.monotonic():
                self._development_store.pop(identity, None)
                return False
            if hmac.compare_digest(str(record["digest"]), digest):
                self._development_store.pop(identity, None)
                return True
            record["attempts"] = int(record["attempts"]) + 1
            if int(record["attempts"]) >= settings.OTP_MAX_ATTEMPTS:
                self._development_store.pop(identity, None)
                raise HTTPException(status_code=429, detail="Too many invalid attempts. Request a new code")
            return False


otp_service = OtpService()

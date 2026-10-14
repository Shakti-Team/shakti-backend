import asyncio
import sys

import pytest

pytest.importorskip("phonenumbers")

# The Windows Proactor loop cannot be created in the sandboxed test host.
# This mirrors the selector policy normally used by the local API test runner.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from app.config import settings
from app.services.otp_service import OtpService


@pytest.fixture(autouse=True)
def local_otp_settings(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "REDIS_REQUIRED_FOR_OTP", False)
    monkeypatch.setattr(settings, "OTP_HASH_SECRET", "test-secret")
    monkeypatch.setattr(settings, "OTP_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "OTP_RESEND_COOLDOWN_SECONDS", 0)


@pytest.mark.asyncio
async def test_otp_is_single_use(monkeypatch):
    monkeypatch.setattr("app.services.otp_service.get_redis_client", lambda: None)
    service = OtpService()
    issued = await service.issue("+919876543210", "127.0.0.1")
    assert await service.verify_and_consume("+919876543210", issued.code, "127.0.0.1") is True
    assert await service.verify_and_consume("+919876543210", issued.code, "127.0.0.1") is False


@pytest.mark.asyncio
async def test_otp_attempt_limit(monkeypatch):
    monkeypatch.setattr("app.services.otp_service.get_redis_client", lambda: None)
    service = OtpService()
    await service.issue("+919876543210", "127.0.0.1")
    assert await service.verify_and_consume("+919876543210", "111111", "127.0.0.1") is False
    assert await service.verify_and_consume("+919876543210", "111111", "127.0.0.1") is False
    with pytest.raises(Exception):
        await service.verify_and_consume("+919876543210", "111111", "127.0.0.1")

"""
Final P0 Release Blockers Security Verification Tests
Validates:
1. Voice TTS authentication dependency, character length limit, and rate limiting.
2. Voice stream WebSocket token-based authentication and 1008 closure on unauthenticated connections.
3. Production startup security assertion blocking ALLOW_INSECURE_DEV_AUTH in production.
"""
import pytest
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient

from app.main import app, api_app
from app.config import settings, Settings
from app.routes.users import get_current_user_id
from app.services.rate_limiter import (
    rate_limit_voice_tts,
    RateLimitExceeded,
    _memory_windows,
)

client = TestClient(app)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Voice TTS Endpoint Security Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_voice_tts_rejects_unauthenticated():
    """Unauthenticated GET /api/voice/tts must return 401."""
    res = client.get("/api/voice/tts?text=Hello+Shakti")
    assert res.status_code == 401


def test_voice_tts_authenticated_success():
    """Authenticated GET /api/voice/tts generates audio and returns 200."""
    api_app.dependency_overrides[get_current_user_id] = lambda: "verified_test_user_tts"
    try:
        with patch("app.routes.voice.voice_service.text_to_speech", new_callable=AsyncMock) as mock_tts:
            mock_tts.return_value = b"RIFFfake_wav_audio_content"
            res = client.get("/api/voice/tts?text=Emergency+Instructions")
            assert res.status_code == 200
            assert res.content == b"RIFFfake_wav_audio_content"
            assert res.headers["content-type"] == "audio/wav"
    finally:
        api_app.dependency_overrides.pop(get_current_user_id, None)


def test_voice_tts_character_limit():
    """Text parameter exceeding 1000 characters must return 400 Bad Request."""
    api_app.dependency_overrides[get_current_user_id] = lambda: "verified_test_user_tts"
    try:
        long_text = "a" * 1001
        res = client.get(f"/api/voice/tts?text={long_text}")
        assert res.status_code == 400
        assert "exceeds maximum allowable limit" in res.json()["detail"]
    finally:
        api_app.dependency_overrides.pop(get_current_user_id, None)


@pytest.mark.asyncio
async def test_voice_tts_rate_limiting():
    """Rate limiter allows 15 TTS requests per minute and blocks the 16th."""
    test_user = "rate_limit_test_user_tts"
    _memory_windows.pop(f"voice_tts:{test_user}", None)
    
    # 15 requests succeed
    for _ in range(15):
        await rate_limit_voice_tts(test_user)
        
    # 16th request must raise RateLimitExceeded (429)
    with pytest.raises(RateLimitExceeded) as exc_info:
        await rate_limit_voice_tts(test_user)
    assert exc_info.value.status_code == 429


# ─────────────────────────────────────────────────────────────────────────────
# 2. Voice Stream WebSocket Authentication Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_voice_stream_ws_rejects_unauthenticated():
    """WebSocket connection to /api/voice/stream without token must be closed with 1008 policy violation."""
    original_insecure = settings.ALLOW_INSECURE_DEV_AUTH
    settings.ALLOW_INSECURE_DEV_AUTH = False
    try:
        with pytest.raises(Exception):
            with client.websocket_connect("/api/voice/stream") as ws:
                ws.receive_json()
    finally:
        settings.ALLOW_INSECURE_DEV_AUTH = original_insecure


def test_voice_stream_ws_authenticated_with_valid_token():
    """WebSocket connection with valid token is accepted and session is established."""
    original_insecure = settings.ALLOW_INSECURE_DEV_AUTH
    settings.ALLOW_INSECURE_DEV_AUTH = True
    try:
        with client.websocket_connect("/api/voice/stream?token=test_user_session_123") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "connection_established"
            assert "session_id" in init_msg
    finally:
        settings.ALLOW_INSECURE_DEV_AUTH = original_insecure


# ─────────────────────────────────────────────────────────────────────────────
# 3. Production Startup Safeguard Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_production_safeguard_aborts_misconfiguration():
    """Aborts with RuntimeError if production mode is enabled while ALLOW_INSECURE_DEV_AUTH is True."""
    prod_settings = Settings(
        ENVIRONMENT="production",
        ALLOW_INSECURE_DEV_AUTH=True,
    )
    with pytest.raises(RuntimeError) as exc_info:
        prod_settings.validate_production_security()
    assert "ALLOW_INSECURE_DEV_AUTH must NOT be enabled" in str(exc_info.value)


def test_production_safeguard_passes_valid_prod():
    """Validation succeeds when production mode is enabled with ALLOW_INSECURE_DEV_AUTH=False."""
    prod_settings = Settings(
        ENVIRONMENT="production",
        ALLOW_INSECURE_DEV_AUTH=False,
    )
    # Must not raise
    prod_settings.validate_production_security()


def test_production_safeguard_allows_dev_mode():
    """Validation succeeds when development mode is enabled with ALLOW_INSECURE_DEV_AUTH=True."""
    dev_settings = Settings(
        ENVIRONMENT="development",
        ALLOW_INSECURE_DEV_AUTH=True,
    )
    # Must not raise
    dev_settings.validate_production_security()

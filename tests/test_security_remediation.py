"""
Security Remediation Verification Suite
Tests the 6 critical remediation areas:
1. Document AI authentication & ownership enforcement
2. SOS alert authentication & spoofing prevention
3. Location history privacy & active LocationPermission enforcement
4. Server-side sliding-window rate limiting & abuse prevention
"""
import pytest
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.services.rate_limiter import (
    check_rate_limit,
    rate_limit_sos,
    rate_limit_documents,
    rate_limit_chatbot,
    RateLimitExceeded,
    _memory_windows,
)
from app.services.location_service import LocationService
from app.models.sql_models import User, Guardian, Connection, LocationPermission, DocumentRecord

client = TestClient(app)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Document AI Authentication & Ownership Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_document_image_rejects_unauthenticated():
    """Unauthenticated request to /api/documents/image must return 401."""
    res = client.post(
        "/api/documents/image",
        data={"conversation_id": "conv1", "message": "Test"},
        files={"file": ("test.png", b"\x89PNG\r\n\x1a\nfakecontent", "image/png")},
    )
    assert res.status_code == 401


def test_document_upload_rejects_unauthenticated():
    """Unauthenticated request to /api/documents/upload must return 401."""
    res = client.post(
        "/api/documents/upload",
        data={"conversation_id": "conv1"},
        files={"file": ("test.pdf", b"%PDF-1.4\nfakecontent", "application/pdf")},
    )
    assert res.status_code == 401


def test_document_query_rejects_unauthenticated():
    """Unauthenticated request to /api/documents/{id}/query must return 401."""
    res = client.post(
        "/api/documents/doc_123/query",
        data={"question": "What is this?"},
    )
    assert res.status_code == 401


def test_document_delete_rejects_unauthenticated():
    """Unauthenticated request to DELETE /api/documents/{id} must return 401."""
    res = client.delete("/api/documents/doc_123")
    assert res.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# 2. SOS Alert Authentication & Spoofing Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_sos_rejects_unauthenticated():
    """Unauthenticated POST /api/notifications/sos must return 401."""
    res = client.post(
        "/api/notifications/sos",
        json={
            "user_id": "victim_user_123",
            "latitude": 28.6139,
            "longitude": 77.2090,
            "reason": "Emergency Test",
        },
    )
    assert res.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# 3. Location Route History Privacy Tests
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_location_history_unauthorized_peer_rejected():
    """
    A friend in Connection table whose target has NOT enabled LocationPermission
    must be rejected with ValueError('Unauthorized to view location history').
    """
    loc_service = LocationService()

    # Mock DB session where Connection exists, but LocationPermission is None
    mock_session = AsyncMock()
    
    # 1. Guardian query returns None
    guardian_mock = MagicMock()
    guardian_mock.scalars().first.return_value = None
    
    # 2. Target user and Req user queries
    user_mock = MagicMock()
    user_mock.scalars().first.return_value = None

    # 3. Connection exists
    conn_mock = MagicMock()
    conn_mock.scalars().first.return_value = MagicMock()

    # 4. LocationPermission is None (not shared)
    perm_mock = MagicMock()
    perm_mock.scalars().first.return_value = None

    mock_session.execute.side_effect = [
        guardian_mock,
        user_mock,
        user_mock,
        conn_mock,
        perm_mock,
    ]

    with patch("app.services.location_service.get_db_context") as mock_ctx:
        mock_ctx.return_value.__aenter__.return_value = mock_session
        with pytest.raises(ValueError, match="Unauthorized to view location history"):
            await loc_service.get_route_history(
                target_user_id="target_alice",
                requester_id="friend_bob",
            )


@pytest.mark.anyio
async def test_location_history_authorized_when_permission_granted():
    """
    A friend in Connection table with active enabled LocationPermission
    is authorized to view route history.
    """
    loc_service = LocationService()
    mock_session = AsyncMock()

    # 1. Guardian query returns None
    guardian_mock = MagicMock()
    guardian_mock.scalars().first.return_value = None

    # 2. Target user and Req user queries
    user_mock = MagicMock()
    user_mock.scalars().first.return_value = None

    # 3. Connection exists
    conn_mock = MagicMock()
    conn_mock.scalars().first.return_value = MagicMock()

    # 4. LocationPermission has friend_bob in shared_with and enabled=True
    perm_obj = MagicMock()
    perm_obj.enabled = True
    perm_obj.shared_with = ["friend_bob"]
    perm_mock = MagicMock()
    perm_mock.scalars().first.return_value = perm_obj

    # 5. History records query
    history_mock = MagicMock()
    history_mock.scalars().all.return_value = []

    mock_session.execute.side_effect = [
        guardian_mock,
        user_mock,
        user_mock,
        conn_mock,
        perm_mock,
        history_mock,
    ]

    with patch("app.services.location_service.get_db_context") as mock_ctx:
        mock_ctx.return_value.__aenter__.return_value = mock_session
        result = await loc_service.get_route_history(
            target_user_id="target_alice",
            requester_id="friend_bob",
        )
        assert isinstance(result, dict)
        assert "points" in result


@pytest.mark.anyio
async def test_location_history_guardian_authorized():
    """
    A guardian is authorized to track their child ward.
    """
    loc_service = LocationService()
    mock_session = AsyncMock()

    # 1. Guardian query returns an active Guardian link
    guardian_mock = MagicMock()
    guardian_mock.scalars().first.return_value = MagicMock()

    # 2. History records query
    history_mock = MagicMock()
    history_mock.scalars().all.return_value = []

    mock_session.execute.side_effect = [
        guardian_mock,
        history_mock,
    ]

    with patch("app.services.location_service.get_db_context") as mock_ctx:
        mock_ctx.return_value.__aenter__.return_value = mock_session
        result = await loc_service.get_route_history(
            target_user_id="child_charlie",
            requester_id="parent_david",
        )
        assert isinstance(result, dict)
        assert "points" in result


# ─────────────────────────────────────────────────────────────────────────────
# 4. Rate Limiting Tests
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_rate_limiter_enforces_limit_and_recovers():
    """
    Rate limiter allows up to max_requests in window, then blocks with RateLimitExceeded (429).
    After the window, requests succeed again.
    """
    test_key = "test_rate_user_abc"
    _memory_windows.pop(test_key, None)

    # Max 3 requests in 1 second window
    for _ in range(3):
        await check_rate_limit(key=test_key, max_requests=3, window_seconds=1)

    # 4th request must fail with RateLimitExceeded
    with pytest.raises(RateLimitExceeded) as exc_info:
        await check_rate_limit(key=test_key, max_requests=3, window_seconds=1)
    assert exc_info.value.status_code == 429
    assert "Retry-After" in exc_info.value.headers

    # Wait for window to expire
    await asyncio.sleep(1.1)

    # Must succeed after window expiry
    await check_rate_limit(key=test_key, max_requests=3, window_seconds=1)


@pytest.mark.anyio
async def test_sos_rate_limiter():
    """
    SOS limiter permits 5 alerts within 60s window, blocking the 6th.
    """
    user_id = "test_sos_user_xyz"
    _memory_windows.pop(f"sos:{user_id}", None)

    for _ in range(5):
        await rate_limit_sos(user_id)

    with pytest.raises(RateLimitExceeded) as exc_info:
        await rate_limit_sos(user_id)
    assert exc_info.value.status_code == 429

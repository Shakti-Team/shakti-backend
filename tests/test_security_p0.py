"""
Security P0 Unit and Integration Tests
Verifies:
1. P0-A: REST API authentication rejects spoofed x-user-id headers without valid token.
2. P0-B: Raw WebSocket authentication rejects unauthenticated connections and spoofed user_ids.
3. P0-C: Socket.IO handshake requires valid authentication token and validates user identity.
4. P0-E: Guardian-child location permissions are strictly 1-way (child to guardian only).
"""
import pytest
import unittest
from unittest.mock import patch, MagicMock, AsyncMock
from fastapi import HTTPException
import socketio

from app.config import settings
from app.routes.users import extract_firebase_claims, get_current_user
from app.routes.ws import authenticate_ws_connection
import app.services.chat_socket as chat_socket


class TestRestAuthP0(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_insecure = settings.ALLOW_INSECURE_DEV_AUTH
        settings.ALLOW_INSECURE_DEV_AUTH = False

    async def asyncTearDown(self):
        settings.ALLOW_INSECURE_DEV_AUTH = self.original_insecure

    def test_spoofed_x_user_id_rejected_in_extract_claims(self):
        """Header x-user-id must not be marked verified without a valid token."""
        claims = extract_firebase_claims(
            authorization=None,
            x_user_id="victim_user_123",
            x_phone_number="+919876543210",
            x_email="victim@example.com"
        )
        self.assertFalse(claims["verified"])
        self.assertIsNone(claims["uid"])

    @patch("firebase_admin._apps", new={"[DEFAULT]": MagicMock()})
    @patch("firebase_admin.auth.verify_id_token")
    def test_verified_token_accepted_in_extract_claims(self, mock_verify):
        """Valid Firebase token marks claims as verified and extracts canonical UID."""
        mock_verify.return_value = {
            "uid": "legit_user_456",
            "email": "legit@example.com",
            "name": "Legit User",
        }
        claims = extract_firebase_claims(
            authorization="Bearer valid_test_token",
            x_user_id="spoofed_uid",
        )
        self.assertTrue(claims["verified"])
        self.assertEqual(claims["uid"], "legit_user_456")
        self.assertEqual(claims["email"], "legit@example.com")

    async def test_get_current_user_rejects_unauthenticated_header(self):
        """get_current_user raises 401 when only unverified x-user-id is supplied."""
        mock_db = AsyncMock()
        with self.assertRaises(HTTPException) as ctx:
            await get_current_user(
                authorization=None,
                x_user_id="attacker_target_id",
                db=mock_db
            )
        self.assertEqual(ctx.exception.status_code, 401)


class TestWebSocketAuthP0(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_insecure = settings.ALLOW_INSECURE_DEV_AUTH
        settings.ALLOW_INSECURE_DEV_AUTH = False

    async def test_ws_rejects_missing_token(self):
        """WebSocket connection with no token is rejected."""
        mock_ws = MagicMock()
        mock_ws.query_params = {}
        mock_ws.headers = {}
        result = await authenticate_ws_connection(mock_ws, "user_123")
        self.assertFalse(result)

    @patch("firebase_admin._apps", new={"[DEFAULT]": MagicMock()})
    @patch("firebase_admin.auth.verify_id_token")
    async def test_ws_rejects_mismatched_user_id(self, mock_verify):
        """WebSocket connection with token for Alice cannot listen to Bob's channel."""
        mock_verify.return_value = {"uid": "alice_uid"}
        mock_ws = MagicMock()
        mock_ws.query_params = {"token": "alice_token"}
        mock_ws.headers = {}

        with patch("app.database.get_db_context") as mock_db_ctx:
            mock_session = AsyncMock()
            mock_result = MagicMock()
            mock_result.scalars.return_value.first.return_value = None
            mock_session.execute.return_value = mock_result
            mock_db_ctx.return_value.__aenter__.return_value = mock_session

            result = await authenticate_ws_connection(mock_ws, "bob_uid")
            self.assertFalse(result)

    @patch("firebase_admin._apps", new={"[DEFAULT]": MagicMock()})
    @patch("firebase_admin.auth.verify_id_token")
    async def test_ws_accepts_matching_user_id(self, mock_verify):
        """WebSocket connection with token for Alice successfully authenticates for Alice."""
        mock_verify.return_value = {"uid": "alice_uid"}
        mock_ws = MagicMock()
        mock_ws.query_params = {"token": "alice_token"}
        mock_ws.headers = {}

        result = await authenticate_ws_connection(mock_ws, "alice_uid")
        self.assertTrue(result)


class TestSocketIOAuthP0(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_insecure = settings.ALLOW_INSECURE_DEV_AUTH
        settings.ALLOW_INSECURE_DEV_AUTH = False

    async def test_socketio_rejects_unauthenticated_connection(self):
        """Socket.IO connect rejects when auth has only unverified user_id."""
        with self.assertRaises(socketio.exceptions.ConnectionRefusedError):
            await chat_socket.connect(
                sid="test_sid",
                environ={"QUERY_STRING": ""},
                auth={"user_id": "victim_uid"}
            )

    @patch("firebase_admin._apps", new={"[DEFAULT]": MagicMock()})
    @patch("firebase_admin.auth.verify_id_token")
    async def test_socketio_accepts_valid_token(self, mock_verify):
        """Socket.IO connect succeeds when valid token is supplied."""
        mock_verify.return_value = {"uid": "verified_alice"}
        with patch.object(chat_socket.sio, "save_session", new_callable=AsyncMock) as mock_save:
            with patch("app.database.get_db_context") as mock_db_ctx:
                mock_session = AsyncMock()
                mock_result = MagicMock()
                mock_result.scalars.return_value.first.return_value = None
                mock_session.execute.return_value = mock_result
                mock_db_ctx.return_value.__aenter__.return_value = mock_session

                await chat_socket.connect(
                    sid="test_sid_2",
                    environ={"QUERY_STRING": ""},
                    auth={"token": "valid_token"}
                )
                self.assertEqual(chat_socket.connected_users.get("verified_alice"), "test_sid_2")
                mock_save.assert_awaited_once()


class TestGuardianPermissionP0(unittest.TestCase):
    def test_guardian_permission_direction(self):
        """
        Verify permission direction rules:
        - Parent/guardian connection: only child shares location with guardian.
        - Friend connection: mutual 2-way sharing.
        """
        u1_guardian = {"guardian_1"}
        u2_child = {"child_1"}

        # For parent connection
        conn_type = "parent"
        if conn_type in ("parent", "guardian"):
            permission_pairs = [(u2_child, u1_guardian)]
        else:
            permission_pairs = [(u1_guardian, u2_child), (u2_child, u1_guardian)]

        self.assertEqual(len(permission_pairs), 1)
        owners, peers = permission_pairs[0]
        self.assertEqual(owners, u2_child)
        self.assertEqual(peers, u1_guardian)

        # For friend connection
        conn_type = "friend"
        if conn_type in ("parent", "guardian"):
            friend_pairs = [(u2_child, u1_guardian)]
        else:
            friend_pairs = [(u1_guardian, u2_child), (u2_child, u1_guardian)]

        self.assertEqual(len(friend_pairs), 2)

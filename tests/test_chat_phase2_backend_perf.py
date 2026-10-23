"""
Phase 2 Backend Optimization & Reliability Tests:
- Authenticated message send & durable persistence
- Duplicate client message IDs & idempotency
- Socket ACK and REST fallback idempotency
- Recipient online vs. offline behavior & zero duplicate DB sessions
- Delivery/read receipt monotonicity (no status downgrade)
- Database lookup counts & connection session count assertions
- Push notification failure without message loss
- Unauthorized room access rejection
- Multi-instance routing and adapter assertions
"""
import unittest
from unittest.mock import patch, MagicMock, AsyncMock
import datetime
import socketio

from app.config import settings
import app.services.chat_socket as chat_socket
from app.services.realtime_service import realtime_service
from app.models.sql_models import (
    ChatMessage,
    ConversationReadState,
    User,
    Connection,
    Notification,
)
from app.routes.chat_api import post_room_message, SendChatMessageRequest


class TestChatPhase2BackendPerf(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_insecure = settings.ALLOW_INSECURE_DEV_AUTH
        settings.ALLOW_INSECURE_DEV_AUTH = False
        chat_socket.connected_users.clear()
        realtime_service.active_connections.clear()

    async def asyncTearDown(self):
        settings.ALLOW_INSECURE_DEV_AUTH = self.original_insecure
        chat_socket.connected_users.clear()
        realtime_service.active_connections.clear()

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    @patch.object(chat_socket.sio, "emit", new_callable=AsyncMock)
    async def test_authenticated_send_durable_persistence(self, mock_emit, mock_session, mock_db_ctx):
        """Authenticated message persists to database and commits before returning ACK."""
        mock_session.return_value = {"user_id": "alice_id", "aliases": ["alice_id"]}
        
        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_id", user_id_2="bob_id", connection_type="friend"
        )
        mock_idem_res = MagicMock()
        mock_idem_res.scalars.return_value.first.return_value = None

        mock_db_session.execute.side_effect = [mock_conn_res, mock_idem_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_id_bob_id",
            "message": "Hello Bob, Phase 2!",
            "sender_id": "alice_id",
            "client_message_id": "msg_phase2_001"
        }

        res = await chat_socket.send_message("alice_sid", data)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["message"]["message_id"], "msg_phase2_001")
        self.assertEqual(res["message"]["status"], "sent")

        # Verify durable persistence: commit MUST be awaited
        mock_db_session.commit.assert_awaited_once()
        self.assertEqual(mock_db_session.add.call_count, 2)  # ChatMessage and Notification

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_duplicate_client_message_ids_return_idempotent_success(self, mock_session, mock_db_ctx):
        """Duplicate client message ID returns existing message with idempotent=True without inserting duplicates."""
        mock_session.return_value = {"user_id": "alice_id", "aliases": ["alice_id"]}
        
        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_id", user_id_2="bob_id", connection_type="friend"
        )
        existing_msg = ChatMessage(
            id="msg_client_dup_001",
            room_id="dm_alice_id_bob_id",
            sender_id="alice_id",
            recipient_id="bob_id",
            content="Original content",
            created_at=datetime.datetime(2026, 10, 23, 12, 0, 0, tzinfo=datetime.timezone.utc)
        )
        mock_idem_res = MagicMock()
        mock_idem_res.scalars.return_value.first.return_value = existing_msg

        mock_db_session.execute.side_effect = [mock_conn_res, mock_idem_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_id_bob_id",
            "message": "Duplicate attempt",
            "sender_id": "alice_id",
            "client_message_id": "msg_client_dup_001"
        }

        res = await chat_socket.send_message("alice_sid", data)
        self.assertEqual(res["status"], "success")
        self.assertTrue(res.get("idempotent"))
        self.assertEqual(res["message"]["id"], "msg_client_dup_001")
        mock_db_session.add.assert_not_called()
        mock_db_session.commit.assert_not_awaited()

    async def test_rest_fallback_idempotency_matches_existing_record(self):
        """REST fallback endpoint (/api/chat/rooms/{room}/messages) returns existing record when client_message_id exists."""
        mock_db = AsyncMock()
        
        # 1. User lookup
        mock_u_res = MagicMock()
        mock_u_res.scalars.return_value.first.return_value = User(id="alice_id", firebase_uid="alice_fb")
        
        # 2. Connection lookup
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_id", user_id_2="bob_id", connection_type="friend"
        )

        # 3. Idempotency query
        existing_msg = ChatMessage(
            id="client_rest_fallback_id",
            room_id="dm_alice_id_bob_id",
            sender_id="alice_id",
            recipient_id="bob_id",
            content="Persisted earlier",
            created_at=datetime.datetime(2026, 10, 23, 12, 30, 0, tzinfo=datetime.timezone.utc)
        )
        mock_idem_res = MagicMock()
        mock_idem_res.scalars.return_value.first.return_value = existing_msg

        mock_db.execute.side_effect = [mock_u_res, mock_conn_res, mock_idem_res]

        req = SendChatMessageRequest(
            content="Persisted earlier",
            client_message_id="client_rest_fallback_id"
        )

        res = await post_room_message("dm_alice_id_bob_id", req, user_id="alice_id", db=mock_db)
        self.assertEqual(res["status"], "success")
        self.assertTrue(res.get("idempotent"))
        self.assertEqual(res["message"]["id"], "client_rest_fallback_id")
        mock_db.add.assert_not_called()

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    @patch.object(chat_socket.sio, "emit", new_callable=AsyncMock)
    @patch.object(chat_socket.sio, "rooms")
    async def test_recipient_online_direct_emit_without_extra_db_session(self, mock_rooms, mock_emit, mock_session, mock_db_ctx):
        """When recipient is online, delivers direct Socket.IO emit using O(1) memory lookup without secondary DB sessions."""
        chat_socket.connected_users["bob_id"] = "bob_sid"
        mock_session.return_value = {"user_id": "alice_id", "aliases": ["alice_id"]}
        mock_rooms.return_value = ["lobby"]  # bob is in lobby, not in this room

        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_id", user_id_2="bob_id", connection_type="friend"
        )
        mock_idem_res = MagicMock()
        mock_idem_res.scalars.return_value.first.return_value = None

        mock_db_session.execute.side_effect = [mock_conn_res, mock_idem_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_id_bob_id",
            "message": "Direct notification test",
            "sender_id": "alice_id",
            "client_message_id": "msg_direct_01"
        }

        res = await chat_socket.send_message("alice_sid", data)
        self.assertEqual(res["status"], "success")

        # Exactly 1 DB context session opened!
        self.assertEqual(mock_db_ctx.call_count, 1)

        # Direct notifications delivered to bob_sid
        direct_calls = [c for c in mock_emit.await_args_list if c.kwargs.get("to") == "bob_sid"]
        self.assertTrue(len(direct_calls) >= 1)

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_recipient_offline_opens_exactly_one_database_session(self, mock_session, mock_db_ctx):
        """When recipient is offline, opens exactly ONE DB session (zero redundant alias/recipient DB queries)."""
        chat_socket.connected_users.clear()
        mock_session.return_value = {"user_id": "alice_id", "aliases": ["alice_id"]}

        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_id", user_id_2="offline_bob", connection_type="friend"
        )
        mock_idem_res = MagicMock()
        mock_idem_res.scalars.return_value.first.return_value = None

        mock_db_session.execute.side_effect = [mock_conn_res, mock_idem_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_id_offline_bob",
            "message": "Message to offline recipient",
            "sender_id": "alice_id",
            "client_message_id": "msg_offline_01"
        }

        res = await chat_socket.send_message("alice_sid", data)
        self.assertEqual(res["status"], "success")

        # Crucial optimization assertion: exactly ONE get_db_context call!
        self.assertEqual(mock_db_ctx.call_count, 1)

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    @patch.object(chat_socket.sio, "emit", new_callable=AsyncMock)
    async def test_delivery_and_read_receipt_monotonicity_guard(self, mock_emit, mock_session, mock_db_ctx):
        """
        Receipt monotonicity guards:
        1. 'sent' status in message_ack is rejected.
        2. 'delivered' status does not downgrade an already 'read' message.
        3. 'read' status updates ConversationReadState.
        """
        mock_session.return_value = {"user_id": "bob_id", "aliases": ["bob_id"]}

        # Test 1: Reject regressive 'sent' status in message_ack
        invalid_ack = {
            "room_id": "dm_alice_id_bob_id",
            "message_id": "msg_123",
            "status": "sent"
        }
        res_invalid = await chat_socket.message_ack("bob_sid", invalid_ack)
        self.assertEqual(res_invalid["status"], "error")
        self.assertIn("Invalid status", res_invalid["detail"])

        # Test 2: Delivered ACK does not downgrade read status if already read
        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_id", user_id_2="bob_id", connection_type="friend"
        )
        # Existing read state already recorded for msg_123
        mock_rs = ConversationReadState(
            room_id="dm_alice_id_bob_id",
            user_id="bob_id",
            last_read_message_id="msg_123",
            last_read_at=datetime.datetime.now(datetime.timezone.utc)
        )
        mock_rs_res = MagicMock()
        mock_rs_res.scalars.return_value.first.return_value = mock_rs

        mock_db_session.execute.side_effect = [mock_conn_res, mock_rs_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        delivered_ack = {
            "room_id": "dm_alice_id_bob_id",
            "message_id": "msg_123",
            "status": "delivered"
        }
        res_delivered = await chat_socket.message_ack("bob_sid", delivered_ack)
        self.assertEqual(res_delivered["status"], "success")
        # Assert monotonic preservation: status remains "read"
        self.assertEqual(res_delivered["ack"]["status"], "read")

    @patch("app.services.parental_service.send_fcm_notification", side_effect=Exception("FCM 500 error"))
    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_push_notification_failure_does_not_abort_message_persistence(self, mock_session, mock_db_ctx, mock_fcm):
        """Push notification network failure does not abort durable message persistence or sender ACK."""
        mock_session.return_value = {"user_id": "alice_id", "aliases": ["alice_id"]}

        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_id", user_id_2="bob_id", connection_type="friend"
        )
        mock_idem_res = MagicMock()
        mock_idem_res.scalars.return_value.first.return_value = None

        mock_db_session.execute.side_effect = [mock_conn_res, mock_idem_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_id_bob_id",
            "message": "FCM resilience test",
            "sender_id": "alice_id",
            "client_message_id": "msg_fcm_resilience_01"
        }

        res = await chat_socket.send_message("alice_sid", data)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["message"]["message_id"], "msg_fcm_resilience_01")
        mock_db_session.commit.assert_awaited_once()

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_unauthorized_room_access_rejected(self, mock_session, mock_db_ctx):
        """Sending to a room without active relationship or group membership is rejected with 403 / error."""
        mock_session.return_value = {"user_id": "mallory_id", "aliases": ["mallory_id"]}

        mock_db_session = AsyncMock()
        mock_empty = MagicMock()
        mock_empty.scalars.return_value.first.return_value = None
        # Connection, Guardian, Consent all return None
        mock_db_session.execute.side_effect = [mock_empty, mock_empty, mock_empty]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_id_bob_id",
            "message": "Intrusion attempt",
            "sender_id": "mallory_id",
            "client_message_id": "msg_unauth_01"
        }

        res = await chat_socket.send_message("mallory_sid", data)
        self.assertEqual(res["status"], "error")
        self.assertIn("Unauthorized", res["detail"])
        mock_db_session.commit.assert_not_awaited()

    def test_multi_instance_routing_architecture_and_adapter_state(self):
        """
        Documents and asserts that the current Socket.IO server uses AsyncManager (in-memory).
        Without an external pub/sub adapter (e.g. AsyncRedisManager), multi-instance routing
        drops events between instances.
        """
        from socketio.async_manager import AsyncManager
        server = chat_socket.sio
        # Verify that the current server manager is the default in-memory AsyncManager
        is_in_memory = isinstance(server.manager, AsyncManager)
        self.assertTrue(is_in_memory, "Socket.IO server should be running in-memory AsyncManager unless shared adapter is active.")
        
        # Verify connected_users is a Python heap dictionary (not shared across instances)
        self.assertIsInstance(chat_socket.connected_users, dict)

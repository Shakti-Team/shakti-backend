"""
P1 Chat Reliability, Socket.IO Acknowledgement, Idempotency, Room Authorization and Unread Counts Tests
"""
import pytest
import unittest
from unittest.mock import patch, MagicMock, AsyncMock
import datetime
from sqlalchemy.exc import IntegrityError

from app.config import settings
import app.services.chat_socket as chat_socket
from app.models.sql_models import ChatMessage, ConversationReadState, User, Connection, GroupMember
from app.routes.chat_api import compute_user_unread_counts


class TestChatReliabilityP1(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_insecure = settings.ALLOW_INSECURE_DEV_AUTH
        settings.ALLOW_INSECURE_DEV_AUTH = False

    async def asyncTearDown(self):
        settings.ALLOW_INSECURE_DEV_AUTH = self.original_insecure

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "emit", new_callable=AsyncMock)
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_message_ack_delivered_broadcasts_to_room(self, mock_session, mock_emit, mock_db_ctx):
        """Authorized message_ack forwards delivery receipt to counterparties in the room."""
        mock_session.return_value = {"user_id": "bob_uid", "aliases": ["bob_uid"]}

        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_uid", user_id_2="bob_uid", connection_type="friend"
        )
        mock_db_session.execute.return_value = mock_conn_res
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        ack_data = {
            "room_id": "dm_alice_uid_bob_uid",
            "message_id": "msg_12345",
            "status": "delivered"
        }

        res = await chat_socket.message_ack("bob_sid", ack_data)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["ack"]["status"], "delivered")
        self.assertEqual(res["ack"]["message_id"], "msg_12345")

        # Verify broadcast
        mock_emit.assert_awaited_once()
        args, kwargs = mock_emit.await_args
        self.assertEqual(args[0], "message_ack")
        self.assertEqual(kwargs.get("room"), "dm_alice_uid_bob_uid")
        self.assertEqual(kwargs.get("skip_sid"), "bob_sid")

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_message_ack_unauthorized_user_rejected(self, mock_session, mock_db_ctx):
        """Unauthorized non-participant cannot emit message_ack or advance read state."""
        mock_session.return_value = {"user_id": "mallory_uid", "aliases": ["mallory_uid"]}

        mock_db_session = AsyncMock()
        mock_res = MagicMock()
        mock_res.scalars.return_value.first.return_value = None  # No connection found
        mock_db_session.execute.return_value = mock_res
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        ack_data = {
            "room_id": "dm_alice_uid_bob_uid",
            "message_id": "msg_99999",
            "status": "read"
        }

        res = await chat_socket.message_ack("mallory_sid", ack_data)
        self.assertEqual(res.get("status"), "error")
        self.assertIn("Unauthorized", res.get("detail", ""))

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "emit", new_callable=AsyncMock)
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_message_ack_read_updates_conversation_read_state_monotonically(self, mock_session, mock_emit, mock_db_ctx):
        """message_ack with status 'read' updates ConversationReadState in database monotonically."""
        mock_session.return_value = {"user_id": "bob_uid", "aliases": ["bob_uid"]}

        mock_db_session = AsyncMock()
        # 1. Connection check returns active connection
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_uid", user_id_2="bob_uid", connection_type="friend"
        )
        # 2. ConversationReadState query returns existing older read state
        old_read_state = ConversationReadState(
            id="crs_1",
            room_id="dm_alice_uid_bob_uid",
            user_id="bob_uid",
            last_read_message_id="msg_old",
            last_read_at=datetime.datetime(2026, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc)
        )
        mock_crs_res = MagicMock()
        mock_crs_res.scalars.return_value.first.return_value = old_read_state

        mock_db_session.execute.side_effect = [mock_conn_res, mock_crs_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        ack_data = {
            "room_id": "dm_alice_uid_bob_uid",
            "message_id": "msg_new",
            "status": "read"
        }

        res = await chat_socket.message_ack("bob_sid", ack_data)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["ack"]["status"], "read")
        self.assertEqual(old_read_state.last_read_message_id, "msg_new")
        self.assertGreater(old_read_state.last_read_at, datetime.datetime(2026, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc))
        mock_db_session.commit.assert_awaited()

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_send_message_unauthorized_dm_rejected(self, mock_session, mock_db_ctx):
        """User not part of the DM room is rejected."""
        mock_session.return_value = {"user_id": "mallory_uid", "aliases": ["mallory_uid"]}

        mock_db_session = AsyncMock()
        mock_res = MagicMock()
        mock_res.scalars.return_value.first.return_value = None
        mock_db_session.execute.return_value = mock_res
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_uid_bob_uid",
            "message": "I am an attacker trying to inject a message into Alice and Bob's chat",
            "sender_id": "mallory_uid"
        }

        res = await chat_socket.send_message("mallory_sid", data)
        self.assertEqual(res.get("status"), "error")
        self.assertIn("Unauthorized", res.get("detail", ""))

    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_send_message_spoofed_sender_id_rejected(self, mock_session):
        """User cannot forge another sender_id in data."""
        mock_session.return_value = {"user_id": "mallory_uid", "aliases": ["mallory_uid"]}

        data = {
            "room_id": "dm_alice_uid_bob_uid",
            "message": "Forging Alice's identity",
            "sender_id": "alice_uid"  # Spoofed!
        }

        res = await chat_socket.send_message("mallory_sid", data)
        self.assertEqual(res.get("status"), "error")
        self.assertIn("Forbidden", res.get("detail", ""))

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_send_message_revoked_friendship_rejected(self, mock_session, mock_db_ctx):
        """If friendship is revoked/deleted, sending message to DM is rejected."""
        mock_session.return_value = {"user_id": "alice_uid", "aliases": ["alice_uid"]}

        mock_db_session = AsyncMock()
        # DB query returns no accepted Connection or Guardian
        mock_res = MagicMock()
        mock_res.scalars.return_value.first.return_value = None
        mock_db_session.execute.return_value = mock_res
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_uid_bob_uid",
            "message": "Hey Bob after unfriending",
            "sender_id": "alice_uid"
        }

        res = await chat_socket.send_message("alice_sid", data)
        self.assertEqual(res.get("status"), "error")
        self.assertIn("Unauthorized", res.get("detail", ""))

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_send_message_user_ids_with_underscores(self, mock_session, mock_db_ctx):
        """User IDs containing underscores (e.g. user_123_abc and user_456_def) correctly match and authorize."""
        mock_session.return_value = {"user_id": "user_123_abc", "aliases": ["user_123_abc"]}

        mock_db_session = AsyncMock()
        # Connection check returns active connection
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="user_123_abc", user_id_2="user_456_def", connection_type="friend"
        )
        # Idempotency check returns None
        mock_idem_res = MagicMock()
        mock_idem_res.scalars.return_value.first.return_value = None

        mock_db_session.execute.side_effect = [mock_conn_res, mock_idem_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_user_123_abc_user_456_def",
            "message": "Testing underscore UIDs",
            "sender_id": "user_123_abc",
            "client_message_id": "msg_under_01"
        }

        res = await chat_socket.send_message("u_sid", data)
        self.assertEqual(res.get("status"), "success")
        mock_db_session.add.assert_called()

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_two_intentional_identical_messages_within_four_seconds_both_preserved(self, mock_session, mock_db_ctx):
        """
        Two intentional identical messages sent within 4 seconds with distinct client message IDs
        MUST BOTH BE PRESERVED and not silently discarded.
        """
        chat_socket.connected_users["bob_uid"] = "bob_sid"
        mock_session.return_value = {"user_id": "alice_uid", "aliases": ["alice_uid"]}

        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_uid", user_id_2="bob_uid", connection_type="friend"
        )
        # Idempotency check returns None for both distinct IDs
        mock_idem_res1 = MagicMock()
        mock_idem_res1.scalars.return_value.first.return_value = None
        mock_idem_res2 = MagicMock()
        mock_idem_res2.scalars.return_value.first.return_value = None

        mock_db_session.execute.side_effect = [
            mock_conn_res, mock_idem_res1,
            mock_conn_res, mock_idem_res2,
        ]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        # First message: "Yes"
        data1 = {
            "room_id": "dm_alice_uid_bob_uid",
            "client_message_id": "msg_distinct_001",
            "message": "Yes",
            "sender_id": "alice_uid"
        }
        res1 = await chat_socket.send_message("alice_sid", data1)
        self.assertEqual(res1.get("status"), "success")
        self.assertEqual(res1["message"]["message_id"], "msg_distinct_001")
        self.assertFalse(res1.get("deduplicated", False))

        # Second message: "Yes" sent 1 second later with distinct client ID
        data2 = {
            "room_id": "dm_alice_uid_bob_uid",
            "client_message_id": "msg_distinct_002",
            "message": "Yes",
            "sender_id": "alice_uid"
        }
        res2 = await chat_socket.send_message("alice_sid", data2)
        self.assertEqual(res2.get("status"), "success")
        self.assertEqual(res2["message"]["message_id"], "msg_distinct_002")
        self.assertFalse(res2.get("deduplicated", False))

        # Both messages were added to db session
        self.assertEqual(mock_db_session.add.call_count, 4)  # 2 ChatMessages + 2 Notifications

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_send_message_idempotent_with_client_message_id(self, mock_session, mock_db_ctx):
        """Retrying send_message with existing client_message_id returns existing record without re-insert or re-emit."""
        mock_session.return_value = {"user_id": "alice_uid", "aliases": ["alice_uid"]}

        existing_msg = ChatMessage(
            id="client_id_001",
            room_id="dm_alice_uid_bob_uid",
            sender_id="alice_uid",
            recipient_id="bob_uid",
            content="Hello Bob!",
            created_at=datetime.datetime.now(datetime.timezone.utc)
        )

        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_uid", user_id_2="bob_uid", connection_type="friend"
        )
        mock_idem_res = MagicMock()
        mock_idem_res.scalars.return_value.first.return_value = existing_msg
        mock_db_session.execute.side_effect = [mock_conn_res, mock_idem_res]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_uid_bob_uid",
            "client_message_id": "client_id_001",
            "message": "Hello Bob!",
            "sender_id": "alice_uid",
            "recipient_id": "bob_uid"
        }

        res = await chat_socket.send_message("alice_sid", data)
        self.assertEqual(res.get("status"), "success")
        self.assertTrue(res.get("idempotent"))
        self.assertEqual(res["message"]["message_id"], "client_id_001")
        mock_db_session.add.assert_not_called()

    @patch("app.services.chat_socket.get_db_context")
    @patch.object(chat_socket.sio, "get_session", new_callable=AsyncMock)
    async def test_send_message_concurrent_submission_race_safe(self, mock_session, mock_db_ctx):
        """
        Concurrent duplicate submissions hitting IntegrityError on primary key chosen_msg_id
        rollback cleanly and return the winning persisted message with idempotent=True.
        """
        mock_session.return_value = {"user_id": "alice_uid", "aliases": ["alice_uid"]}

        existing_msg = ChatMessage(
            id="race_msg_999",
            room_id="dm_alice_uid_bob_uid",
            sender_id="alice_uid",
            recipient_id="bob_uid",
            content="Concurrent test",
            created_at=datetime.datetime.now(datetime.timezone.utc)
        )

        mock_db_session = AsyncMock()
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.first.return_value = Connection(
            id="c1", user_id_1="alice_uid", user_id_2="bob_uid", connection_type="friend"
        )
        # 1. Initial check returns None (passed concurrent gate)
        mock_idem_res1 = MagicMock()
        mock_idem_res1.scalars.return_value.first.return_value = None

        # 2. Commit raises IntegrityError (other concurrent worker committed first)
        mock_db_session.commit.side_effect = IntegrityError("duplicate key", params={}, orig=Exception())

        # 3. Post-rollback query finds the winning row
        mock_idem_res2 = MagicMock()
        mock_idem_res2.scalars.return_value.first.return_value = existing_msg

        mock_db_session.execute.side_effect = [mock_conn_res, mock_idem_res1, mock_idem_res2]
        mock_db_ctx.return_value.__aenter__.return_value = mock_db_session

        data = {
            "room_id": "dm_alice_uid_bob_uid",
            "client_message_id": "race_msg_999",
            "message": "Concurrent test",
            "sender_id": "alice_uid"
        }

        res = await chat_socket.send_message("alice_sid", data)
        self.assertEqual(res.get("status"), "success")
        self.assertTrue(res.get("idempotent"))
        self.assertEqual(res["message"]["message_id"], "race_msg_999")
        mock_db_session.rollback.assert_awaited()

    async def test_unread_counts_excludes_own_messages_and_filters_by_read_timestamp(self):
        """
        compute_user_unread_counts:
        1. Excludes user's own sent messages.
        2. Filters messages before last_read_at timestamp.
        3. Returns counts keyed by both room_id and counterparty id.
        """
        mock_db = AsyncMock()

        # 1. User lookup
        mock_u_res = MagicMock()
        mock_u_res.scalars.return_value.first.return_value = User(
            id="user_alice", firebase_uid="alice_fb_uid", phone_number="+919876543210"
        )

        # 2. Group membership
        mock_gm_res = MagicMock()
        mock_gm_res.all.return_value = [("group_safety_circle",)]

        # 3. Connection
        mock_conn_res = MagicMock()
        mock_conn_res.scalars.return_value.all.return_value = [
            Connection(id="c1", user_id_1="user_alice", user_id_2="user_bob", connection_type="friend")
        ]

        # 4. ConversationReadState: read state exists for DM with older timestamp
        dm_room = "dm_user_alice_user_bob"
        mock_rs_res = MagicMock()
        mock_rs_res.scalars.return_value.all.return_value = [
            ConversationReadState(
                id="crs_1",
                room_id=dm_room,
                user_id="user_alice",
                last_read_at=datetime.datetime(2026, 1, 1, 0, 0, 0)
            )
        ]

        # 5. Count query results: sorted rooms are dm_room (first, 2 unread), then group_room (second, 3 unread)
        mock_c1 = MagicMock()
        mock_c1.scalar.return_value = 2
        mock_c2 = MagicMock()
        mock_c2.scalar.return_value = 3

        mock_db.execute.side_effect = [
            mock_u_res,
            mock_gm_res,
            mock_conn_res,
            mock_rs_res,
            mock_c1,
            mock_c2,
        ]

        res = await compute_user_unread_counts(mock_db, "user_alice")
        counts = res["counts"]

        self.assertIn("group_group_safety_circle", counts)
        self.assertEqual(counts["group_group_safety_circle"], 3)
        self.assertIn(dm_room, counts)
        self.assertEqual(counts[dm_room], 2)
        # Check counterparty id key mapping
        self.assertIn("user_bob", counts)
        self.assertEqual(counts["user_bob"], 2)

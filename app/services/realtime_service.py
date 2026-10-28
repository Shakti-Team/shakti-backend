import json
import logging
import asyncio
from typing import Dict, List, Optional
from fastapi import WebSocket
from datetime import datetime
from sqlalchemy import select, or_

from app.database import get_db_context
from app.models.sql_models import ChatMessage, Guardian, Connection, Notification, LiveLocation, User

logger = logging.getLogger(__name__)

class RealtimeService:
    def __init__(self):
        # Maps canonical user_id -> List[WebSocket]
        self.active_connections: Dict[str, List[WebSocket]] = {}

    def is_user_online(self, user_id: str) -> bool:
        """
        Synchronous presence check checking:
        1. Raw WebSockets in this process
        2. Local Socket.IO sessions
        3. Local memory presence cache
        """
        if not user_id:
            return False
        if user_id in self.active_connections and len(self.active_connections[user_id]) > 0:
            return True
        try:
            from app.services.chat_socket import connected_users
            if user_id in connected_users:
                return True
        except Exception:
            pass
        try:
            from app.cache.redis_client import is_user_online_local_sync
            return is_user_online_local_sync(user_id)
        except Exception:
            return False

    async def is_user_online_async(self, user_id: str) -> bool:
        """Asynchronous presence check checking local memory first, then distributed Redis."""
        if not user_id:
            return False
        if self.is_user_online(user_id):
            return True
        try:
            from app.cache.redis_client import is_user_online_distributed
            return await is_user_online_distributed(user_id)
        except Exception:
            return False

    async def connect(self, user_id: str, websocket: WebSocket):
        await websocket.accept()

        # Resolve all aliases for this user in DB
        aliases = {user_id}
        canonical_uid = user_id
        try:
            async with get_db_context() as db_session:
                u_stmt = select(User).where(or_(User.id == user_id, User.firebase_uid == user_id, User.phone_number == user_id))
                u_res = await db_session.execute(u_stmt)
                u = u_res.scalars().first()
                if u:
                    canonical_uid = u.id or u.firebase_uid
                    if u.id: aliases.add(u.id)
                    if u.firebase_uid: aliases.add(u.firebase_uid)
                    if u.phone_number: aliases.add(u.phone_number)
        except Exception:
            pass

        for a in aliases:
            if a not in self.active_connections:
                self.active_connections[a] = []
            if websocket not in self.active_connections[a]:
                self.active_connections[a].append(websocket)

        logger.info(f"User {user_id} connected via WebSocket (registered aliases: {aliases}). Active sessions: {len(self.active_connections[user_id])}")

        # Broadcast online presence to authorized connections and distributed Redis
        try:
            from app.cache.redis_client import set_user_online
            asyncio.create_task(set_user_online(canonical_uid, list(aliases), ttl_seconds=180))
        except Exception as e:
            logger.debug(f"WS presence registration warning: {e}")

        asyncio.create_task(self._notify_presence_change(canonical_uid, is_online=True))

    def disconnect(self, user_id: str, websocket: WebSocket):
        all_keys = list(self.active_connections.keys())
        completely_disconnected = False
        for k in all_keys:
            if websocket in self.active_connections.get(k, []):
                self.active_connections[k].remove(websocket)
                if len(self.active_connections[k]) == 0:
                    del self.active_connections[k]
                    completely_disconnected = True

        if completely_disconnected:
            async def _delayed_disconnect():
                await asyncio.sleep(4)
                if not self.is_user_online(user_id):
                    logger.info(f"User {user_id} completely disconnected from WebSocket.")
                    try:
                        from app.cache.redis_client import set_user_offline
                        await set_user_offline(user_id)
                    except Exception as e:
                        logger.debug(f"WS presence unregistration warning: {e}")
                    from app.services.location_service import location_service
                    await location_service.mark_user_offline(user_id)
                    await self._notify_presence_change(user_id, is_online=False)
            asyncio.create_task(_delayed_disconnect())


    async def _notify_presence_change(self, user_id: str, is_online: bool):
        try:
            from app.services.location_service import location_service
            receivers = await location_service.get_authorized_receivers(user_id)
            if not receivers:
                return

            now_iso = datetime.utcnow().isoformat()
            presence_msg = {
                "type": "user_status",
                "user_id": user_id,
                "is_online": is_online,
                "status": "online" if is_online else "offline",
                "status_text": "🟢 Live Now" if is_online else "⚪ Offline — Last seen just now",
                "last_seen": now_iso,
                "last_seen_at": now_iso,
                "timestamp": now_iso
            }
            for r_id in receivers:
                await self.send_personal_message(r_id, presence_msg)
        except Exception as e:
            logger.debug(f"Presence notification skipped/failed: {e}")

    async def send_personal_message(self, user_id: str, message: dict, preloaded_aliases: Optional[List[str]] = None):
        # If no WebSocket connections exist on this server, immediately return without DB query
        if not self.active_connections:
            return

        connections_to_send = list(self.active_connections.get(user_id, []))
        if not connections_to_send and preloaded_aliases:
            for cand in preloaded_aliases:
                if cand and cand in self.active_connections:
                    for ws in self.active_connections[cand]:
                        if ws not in connections_to_send:
                            connections_to_send.append(ws)

        if not connections_to_send and preloaded_aliases is None:
            try:
                async with get_db_context() as session:
                    u_stmt = select(User).where(or_(User.id == user_id, User.firebase_uid == user_id, User.phone_number == user_id))
                    u_res = await session.execute(u_stmt)
                    u = u_res.scalars().first()
                    if u:
                        for cand in [u.id, u.firebase_uid, u.phone_number]:
                            if cand and cand in self.active_connections:
                                for ws in self.active_connections[cand]:
                                    if ws not in connections_to_send:
                                        connections_to_send.append(ws)
            except Exception:
                pass

        if connections_to_send:
            disconnected = []
            for connection in connections_to_send:
                try:
                    await connection.send_text(json.dumps(message))
                except Exception as e:
                    logger.warning(f"Failed to send WS message to user {user_id}: {e}")
                    disconnected.append(connection)
            for d in disconnected:
                self.disconnect(user_id, d)

    async def broadcast_to_users(self, user_ids: List[str], message: dict):
        for uid in user_ids:
            await self.send_personal_message(uid, message)

    async def handle_message(self, user_id: str, message: dict):
        msg_type = message.get("type")
        if msg_type == "chat":
            receiver_id = message.get("receiver_id")
            if receiver_id:
                message["sender_id"] = user_id
                pair = sorted([user_id, receiver_id])
                room_id = f"dm_{pair[0]}_{pair[1]}"
                content = message.get("content", "")
                sender_name = message.get("sender_name") or "Friend"
                
                chat_msg = ChatMessage(
                    room_id=room_id,
                    sender_id=user_id,
                    recipient_id=receiver_id,
                    content=content,
                    message_type=message.get("msg_type", "text"),
                )
                
                notif = Notification(
                    user_id=receiver_id,
                    sender_id=user_id,
                    sender_name=sender_name,
                    title=f"💬 Message from {sender_name}",
                    message=content[:120],
                    type="chat",
                    priority="normal",
                    data_json={"room_id": room_id, "sender_id": user_id},
                    is_read=False,
                )
                
                async with get_db_context() as session:
                    session.add(chat_msg)
                    session.add(notif)
                    await session.commit()
                    message["id"] = chat_msg.id

                await self.send_personal_message(receiver_id, message)
                await self.send_personal_message(user_id, {"type": "chat_status", "msg_id": message.get("id"), "status": "sent"})

        elif msg_type in ("location", "location_update"):
            lat = message.get("latitude")
            lng = message.get("longitude")
            battery = message.get("battery", 100)
            speed = message.get("speed")
            accuracy = message.get("accuracy")
            bearing = message.get("bearing") or message.get("heading")
            captured_at = message.get("captured_at") or message.get("timestamp")
            status = message.get("status") or "live"
            sequence = message.get("sequence", 0)
            tracking_session_id = message.get("tracking_session_id")
            
            if lat is not None and lng is not None:
                from app.services.location_service import location_service
                asyncio.create_task(
                    location_service.update_live_location(
                        user_id=user_id,
                        lat=float(lat),
                        lng=float(lng),
                        battery=int(battery) if battery is not None else 100,
                        speed=float(speed) if speed is not None else None,
                        accuracy=float(accuracy) if accuracy is not None else None,
                        bearing=float(bearing) if bearing is not None else None,
                        captured_at=captured_at,
                        status=status,
                        sequence=int(sequence) if sequence is not None else 0,
                        tracking_session_id=tracking_session_id,
                    )
                )

        elif msg_type == "subscribe_location":
            target_user_id = message.get("target_user_id")
            if target_user_id:
                try:
                    from app.services.location_service import location_service
                    loc = await location_service.get_user_live_location(target_user_id, user_id)
                    if loc:
                        loc_payload = {
                            "type": "location",
                            **loc,
                        }
                        await self.send_personal_message(user_id, loc_payload)
                except Exception as e:
                    logger.debug(f"Subscribe location error: {e}")

        elif msg_type in ("friend_request", "friend_accept", "friend_update", "friend_removed", "friend_reject", "friend_rejected", "friend_declined"):
            target_uid = message.get("target_user_id") or message.get("to_user_id") or message.get("receiver_id")
            if target_uid and str(target_uid) != str(user_id):
                await self.send_personal_message(str(target_uid), message)

        elif msg_type in ("webrtc_call_start", "webrtc_signal") and (message.get("type") == "webrtc_call_start" or message.get("action") == "start" or "sdp" in message and message.get("type") != "webrtc_call_answer"):
            # WebRTC Call Initiation (1-on-1 or Group)
            caller_id = user_id
            message["caller_id"] = caller_id
            message["type"] = "webrtc_call_start"
            
            targets = message.get("target_user_ids") or []
            if not targets and message.get("receiver_id"):
                targets = [message.get("receiver_id")]
            if not targets and message.get("target_user_id"):
                targets = [message.get("target_user_id")]
                
            room_id = message.get("room_id") or f"call_{user_id}_{int(datetime.utcnow().timestamp())}"
            caller_name = message.get("caller_name") or "Friend"
            is_emergency = bool(message.get("is_emergency", False))
            sdp_offer = message.get("sdp", "")

            # 1. Forward to active WebSocket connections
            for target_id in targets:
                if str(target_id) != str(user_id):
                    await self.send_personal_message(str(target_id), message)
                    
                    # 2. Trigger high-priority FCM VoIP push notification (wakes up receiver even if app is closed)
                    try:
                        from app.services.parental_service import send_fcm_call_notification
                        asyncio.create_task(
                            send_fcm_call_notification(
                                user_id=str(target_id),
                                caller_id=caller_id,
                                caller_name=caller_name,
                                room_id=room_id,
                                sdp_offer=sdp_offer,
                                is_emergency=is_emergency,
                            )
                        )
                    except Exception as e:
                        logger.warning(f"Error triggering Call FCM: {e}")

        elif msg_type in ("webrtc_call_answer", "webrtc_answer"):
            # WebRTC SDP Answer from receiver to caller
            message["type"] = "webrtc_call_answer"
            message["responder_id"] = user_id
            targets = message.get("target_user_ids") or []
            if not targets and message.get("caller_id"):
                targets = [message.get("caller_id")]
            if not targets and message.get("receiver_id"):
                targets = [message.get("receiver_id")]
            for target_id in targets:
                if str(target_id) != str(user_id):
                    await self.send_personal_message(str(target_id), message)

        elif msg_type in ("webrtc_ice", "webrtc_candidate"):
            # WebRTC ICE Candidate exchange
            message["type"] = "webrtc_ice"
            message["sender_id"] = user_id
            targets = message.get("target_user_ids") or []
            if not targets and message.get("target_user_id"):
                targets = [message.get("target_user_id")]
            if not targets and message.get("receiver_id"):
                targets = [message.get("receiver_id")]
            if not targets and message.get("caller_id"):
                targets = [message.get("caller_id")]
            for target_id in targets:
                if str(target_id) != str(user_id):
                    await self.send_personal_message(str(target_id), message)

        elif msg_type in ("webrtc_call_end", "webrtc_call_reject", "webrtc_end"):
            # WebRTC Call End / Reject
            message["type"] = "webrtc_call_end"
            message["sender_id"] = user_id
            targets = message.get("target_user_ids") or []
            if not targets and message.get("target_user_id"):
                targets = [message.get("target_user_id")]
            if not targets and message.get("receiver_id"):
                targets = [message.get("receiver_id")]
            if not targets and message.get("caller_id"):
                targets = [message.get("caller_id")]
            for target_id in targets:
                if str(target_id) != str(user_id):
                    await self.send_personal_message(str(target_id), message)

        elif msg_type in ("webrtc_ringing",):
            # Acknowledge caller that receiver device is ringing
            caller_id = message.get("caller_id")
            if caller_id and str(caller_id) != str(user_id):
                await self.send_personal_message(str(caller_id), message)

        elif msg_type in ("ping", "heartbeat"):
            await self.send_personal_message(
                user_id,
                {
                    "type": "pong",
                    "timestamp": datetime.utcnow().isoformat(),
                    "status": "connected",
                }
            )

    # Alias for compatibility
    process_message = handle_message


realtime_service = RealtimeService()


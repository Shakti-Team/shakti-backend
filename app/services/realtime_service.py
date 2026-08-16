import json
import logging
from typing import Dict, List
from fastapi import WebSocket
from datetime import datetime
from sqlalchemy import select, or_

from app.database import get_db_context
from app.models.sql_models import ChatMessage, Guardian, Notification

logger = logging.getLogger(__name__)

class RealtimeService:
    def __init__(self):
        # Maps user_id -> List[WebSocket]
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, user_id: str, websocket: WebSocket):
        await websocket.accept()
        if user_id not in self.active_connections:
            self.active_connections[user_id] = []
        self.active_connections[user_id].append(websocket)
        logger.info(f"User {user_id} connected via WebSocket. Active sessions: {len(self.active_connections[user_id])}")

    def disconnect(self, user_id: str, websocket: WebSocket):
        if user_id in self.active_connections:
            if websocket in self.active_connections[user_id]:
                self.active_connections[user_id].remove(websocket)
            if len(self.active_connections[user_id]) == 0:
                del self.active_connections[user_id]
        logger.info(f"User {user_id} disconnected from WebSocket.")

    async def send_personal_message(self, user_id: str, message: dict):
        if user_id in self.active_connections:
            disconnected = []
            for connection in self.active_connections[user_id]:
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
        elif msg_type == "location":
            lat = message.get("latitude")
            lng = message.get("longitude")
            
            if lat is not None and lng is not None:
                from app.services.location_service import location_service
                import asyncio
                asyncio.create_task(location_service.update_live_location(user_id, lat, lng, 100))
                
            receivers = message.get("allowed_receivers", [])
            guardian_ids = []
            
            async with get_db_context() as session:
                stmt = select(Guardian).where(or_(Guardian.guardian_id == user_id, Guardian.child_id == user_id))
                res = await session.execute(stmt)
                guardians = res.scalars().all()
                guardian_ids = [g.child_id if g.guardian_id == user_id else g.guardian_id for g in guardians]
            
            all_receivers = list(set(receivers + guardian_ids))
            message["sender_id"] = user_id
            for r_id in all_receivers:
                await self.send_personal_message(r_id, message)
        elif msg_type == "ping":
            await self.send_personal_message(user_id, {"type": "pong"})

    # Alias for compatibility
    process_message = handle_message

realtime_service = RealtimeService()

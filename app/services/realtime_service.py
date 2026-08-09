import logging
from typing import Dict, List, Any
from fastapi import WebSocket

logger = logging.getLogger(__name__)

class RealtimeService:
    def __init__(self):
        # Maps user_id to list of active WebSockets (allows multiple devices)
        self.active_connections: Dict[str, List[WebSocket]] = {}
        # Stores offline messages {user_id: [messages]}
        self.offline_queue: Dict[str, List[dict]] = {}
        # Tracks presence {user_id: "online"/"offline"}
        self.presence: Dict[str, str] = {}

    async def connect(self, user_id: str, websocket: WebSocket):
        await websocket.accept()
        if user_id not in self.active_connections:
            self.active_connections[user_id] = []
        self.active_connections[user_id].append(websocket)
        self.presence[user_id] = "online"
        
        # Send any queued offline messages
        if user_id in self.offline_queue and self.offline_queue[user_id]:
            for msg in self.offline_queue[user_id]:
                await websocket.send_json(msg)
            self.offline_queue[user_id] = []
            
        logger.info(f"User {user_id} connected. Active connections: {len(self.active_connections[user_id])}")
        await self.broadcast_presence(user_id, "online")

    async def disconnect(self, user_id: str, websocket: WebSocket):
        if user_id in self.active_connections:
            if websocket in self.active_connections[user_id]:
                self.active_connections[user_id].remove(websocket)
            if not self.active_connections[user_id]:
                del self.active_connections[user_id]
                self.presence[user_id] = "offline"
                await self.broadcast_presence(user_id, "offline")
        logger.info(f"User {user_id} disconnected.")

    async def send_personal_message(self, user_id: str, message: dict):
        if user_id in self.active_connections:
            # Send to all connected devices for the user
            for connection in self.active_connections[user_id]:
                try:
                    await connection.send_json(message)
                except Exception as e:
                    logger.error(f"Error sending message to {user_id}: {e}")
        else:
            # Queue offline
            if user_id not in self.offline_queue:
                self.offline_queue[user_id] = []
            self.offline_queue[user_id].append(message)
            logger.info(f"User {user_id} offline. Message queued.")

    async def broadcast_presence(self, user_id: str, status: str):
        # Ideally, this would only broadcast to friends/guardians.
        # For this prototype, we'll implement a simple broadcast payload to handle in the receiver logic.
        msg = {
            "type": "presence",
            "user_id": user_id,
            "status": status
        }
        # In a real scenario, fetch friends and guardians from DB and send_personal_message to each.
        # This is a simplification.
        logger.info(f"Broadcasting presence for {user_id}: {status}")

    async def process_message(self, user_id: str, message: dict):
        # Handle incoming WS message (e.g. Chat, Location update)
        msg_type = message.get("type")
        if msg_type == "chat":
            receiver_id = message.get("receiver_id")
            if receiver_id:
                # Add sender context
                message["sender_id"] = user_id
                
                # Save to database
                from app.database import get_database
                from datetime import datetime
                db = get_database()
                db_msg = {
                    "sender_id": user_id,
                    "receiver_id": receiver_id,
                    "content": message.get("content", ""),
                    "type": message.get("msg_type", "text"),
                    "status": "sent",
                    "timestamp": datetime.utcnow()
                }
                res = await db.chat_messages.insert_one(db_msg)
                message["id"] = str(res.inserted_id)

                await self.send_personal_message(receiver_id, message)
                # Echo back a delivered status
                await self.send_personal_message(user_id, {"type": "chat_status", "msg_id": message.get("id"), "status": "sent"})
        elif msg_type == "location":
            # Real-time location stream - broadcast to allowed receivers (e.g., guardians or selected friends)
            lat = message.get("latitude")
            lng = message.get("longitude")
            
            if lat is not None and lng is not None:
                from app.services.location_service import location_service
                import asyncio
                # Upsert to DB so it can be fetched via API
                asyncio.create_task(location_service.update_live_location(user_id, lat, lng, 100))
                
            receivers = message.get("allowed_receivers", [])
            
            from app.database import get_database
            db = get_database()
            guardians = await db.guardians.find({"$or": [{"guardian_id": user_id}, {"child_id": user_id}]}).to_list(None)
            guardian_ids = [g["child_id"] if g["guardian_id"] == user_id else g["guardian_id"] for g in guardians]
            
            all_receivers = list(set(receivers + guardian_ids))
            
            message["sender_id"] = user_id
            for r_id in all_receivers:
                await self.send_personal_message(r_id, message)
        elif msg_type == "ping":
            await self.send_personal_message(user_id, {"type": "pong"})
            
realtime_service = RealtimeService()

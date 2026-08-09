import socketio
import logging
from typing import Dict, Any
import datetime
from app.database import get_database
from app.services.realtime_service import realtime_service

logger = logging.getLogger(__name__)

# Create Async Socket.IO Server
sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins="*")

# Connected users mapping: user_id -> sid
connected_users: Dict[str, str] = {}


@sio.event
async def connect(sid, environ, auth):
    """
    Handle incoming connection.
    auth should contain {'token': 'jwt_token'} or user details.
    For simplicity, assuming auth contains {'user_id': 'id'} after token validation.
    """
    logger.info(f"Socket connected: {sid}")
    # In production, validate JWT from auth['token']
    if auth and "user_id" in auth:
        user_id = auth["user_id"]
        connected_users[user_id] = sid
        # Optionally, broadcast online status
        await sio.save_session(sid, {"user_id": user_id})
        logger.info(f"User {user_id} connected with sid {sid}")
    else:
        logger.warning(f"Connection {sid} rejected: No user_id in auth")
        raise socketio.exceptions.ConnectionRefusedError("Authentication failed")


@sio.event
async def disconnect(sid):
    logger.info(f"Socket disconnected: {sid}")
    session = await sio.get_session(sid)
    if session and "user_id" in session:
        user_id = session["user_id"]
        if user_id in connected_users:
            del connected_users[user_id]


@sio.event
async def join_chat(sid, data):
    """Join a specific chat room"""
    room_id = data.get("room_id")
    if room_id:
        await sio.enter_room(sid, room_id)
        logger.info(f"Socket {sid} joined room {room_id}")


@sio.event
async def leave_chat(sid, data):
    """Leave a specific chat room"""
    room_id = data.get("room_id")
    if room_id:
        await sio.leave_room(sid, room_id)
        logger.info(f"Socket {sid} left room {room_id}")


@sio.event
async def send_message(sid, data):
    """Handle incoming chat message"""
    room_id = data.get("room_id")
    message = data.get("content") or data.get("message")
    
    session = await sio.get_session(sid)
    sender_id = data.get("sender_id") or (session.get("user_id") if session else None)
    
    if room_id and message and sender_id:
        import uuid
        msg_id = str(uuid.uuid4())
        
        data["sender_id"] = sender_id
        data["message_id"] = msg_id
        data["created_at"] = data.get("timestamp") or datetime.datetime.utcnow().isoformat()
        data["status"] = "sent"

        db = get_database()
        if db is not None:
            doc = {
                "message_id": msg_id,
                "client_message_id": data.get("client_message_id"),
                "room_id": room_id,
                "sender_id": sender_id,
                "content": message,
                "is_read": False,
                "created_at": datetime.datetime.utcnow()
            }
            await db["chat_messages"].insert_one(doc)
            
        await sio.emit("receive_message", data, room=room_id, skip_sid=sid)
        
        if room_id.startswith("dm_"):
            parts = room_id.split('_')
            if len(parts) >= 3:
                recipient_id = parts[1] if parts[2] == sender_id else parts[2]
                payload = {
                    "type": "chat_notification",
                    "room_id": room_id,
                    "sender_id": sender_id,
                    "message": message,
                    "message_id": msg_id
                }
                await realtime_service.send_personal_message(recipient_id, payload)
                
        return {"status": "success", "message": data}
    return {"status": "error", "detail": "Missing fields"}


@sio.event
async def typing_start(sid, data):
    room_id = data.get("room_id")
    if room_id:
        await sio.emit("typing_start", data, room=room_id, skip_sid=sid)


@sio.event
async def typing_end(sid, data):
    room_id = data.get("room_id")
    if room_id:
        await sio.emit("typing_end", data, room=room_id, skip_sid=sid)


@sio.event
async def share_location(sid, data):
    """Handle live location updates"""
    room_id = data.get("room_id")  # Can share in a specific chat room
    session = await sio.get_session(sid)
    sender_id = session.get("user_id") if session else None
    
    if room_id:
        await sio.emit("update_location", data, room=room_id, skip_sid=sid)
    elif sender_id:
        # Global map broadcast
        lat = data.get("latitude")
        lng = data.get("longitude")
        battery = data.get("battery", 100)
        
        if lat is not None and lng is not None:
            from app.services.location_service import location_service
            import asyncio
            # Upsert to DB
            asyncio.create_task(location_service.update_live_location(sender_id, lat, lng, battery))
            
            db = get_database()
            # Find guardians
            guardians = await db.guardians.find({"$or": [{"guardian_id": sender_id}, {"child_id": sender_id}]}).to_list(None)
            guardian_ids = [g["child_id"] if g["guardian_id"] == sender_id else g["guardian_id"] for g in guardians]
            
            # Find connections (friends)
            connections = await db.connections.find({"$or": [{"user_id_1": sender_id}, {"user_id_2": sender_id}]}).to_list(None)
            friend_ids = [c["user_id_2"] if c["user_id_1"] == sender_id else c["user_id_1"] for c in connections]
            
            all_receivers = list(set(guardian_ids + friend_ids))
            
            data["sender_id"] = sender_id
            
            # Broadcast to each active receiver
            from app.services.chat_socket import connected_users
            for r_id in all_receivers:
                r_sid = connected_users.get(r_id)
                if r_sid:
                    await sio.emit("update_location", data, to=r_sid)

import socketio
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)

# Create Async Socket.IO Server
sio = socketio.AsyncServer(async_mode='asgi', cors_allowed_origins='*')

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
    if auth and 'user_id' in auth:
        user_id = auth['user_id']
        connected_users[user_id] = sid
        # Optionally, broadcast online status
        await sio.save_session(sid, {'user_id': user_id})
        logger.info(f"User {user_id} connected with sid {sid}")
    else:
        logger.warning(f"Connection {sid} rejected: No user_id in auth")
        raise socketio.exceptions.ConnectionRefusedError('Authentication failed')

@sio.event
async def disconnect(sid):
    logger.info(f"Socket disconnected: {sid}")
    session = await sio.get_session(sid)
    if session and 'user_id' in session:
        user_id = session['user_id']
        if user_id in connected_users:
            del connected_users[user_id]

@sio.event
async def join_chat(sid, data):
    """Join a specific chat room"""
    room_id = data.get('room_id')
    if room_id:
        sio.enter_room(sid, room_id)
        logger.info(f"Socket {sid} joined room {room_id}")

@sio.event
async def leave_chat(sid, data):
    """Leave a specific chat room"""
    room_id = data.get('room_id')
    if room_id:
        sio.leave_room(sid, room_id)
        logger.info(f"Socket {sid} left room {room_id}")

@sio.event
async def send_message(sid, data):
    """Handle incoming chat message"""
    room_id = data.get('room_id')
    message = data.get('message')
    if room_id and message:
        # TODO: Save message to MongoDB
        await sio.emit('receive_message', data, room=room_id, skip_sid=sid)

@sio.event
async def typing_start(sid, data):
    room_id = data.get('room_id')
    if room_id:
        await sio.emit('typing_start', data, room=room_id, skip_sid=sid)

@sio.event
async def typing_end(sid, data):
    room_id = data.get('room_id')
    if room_id:
        await sio.emit('typing_end', data, room=room_id, skip_sid=sid)

@sio.event
async def share_location(sid, data):
    """Handle live location updates"""
    room_id = data.get('room_id') # Can share in a specific chat room
    if room_id:
        await sio.emit('update_location', data, room=room_id, skip_sid=sid)


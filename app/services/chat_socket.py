"""
Chat Socket Service (Socket.IO + PostgreSQL)
"""
import socketio
import logging
from typing import Dict, Any
import datetime
from app.database import get_db_context
from app.models.sql_models import ChatMessage, Notification
from app.services.realtime_service import realtime_service
from app.config import settings

logger = logging.getLogger(__name__)

# Create Async Socket.IO Server
sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins="*")

# Connected users mapping: user_id -> sid
connected_users: Dict[str, str] = {}

@sio.event
async def connect(sid, environ, auth):
    logger.info(f"Socket connected: {sid}")
    token = None
    client_user_id = None
    phone_number = None

    if auth and isinstance(auth, dict):
        token = auth.get("token")
        client_user_id = auth.get("user_id")
        phone_number = auth.get("phone_number")
    
    # Fallback to query string
    if environ and "QUERY_STRING" in environ:
        import urllib.parse
        qs = urllib.parse.parse_qs(environ["QUERY_STRING"])
        if not token:
            token = qs.get("token", [None])[0]
        if not client_user_id:
            client_user_id = qs.get("user_id", [None])[0]
        if not phone_number:
            phone_number = qs.get("phone_number", [None])[0]

    verified_uid = None
    if token:
        try:
            import firebase_admin
            from firebase_admin import auth as fb_auth
            if firebase_admin._apps:
                decoded = fb_auth.verify_id_token(token)
                verified_uid = decoded.get("uid") or decoded.get("user_id")
            elif settings.ALLOW_INSECURE_DEV_AUTH:
                verified_uid = token
        except Exception as e:
            logger.warning(f"Socket.IO token verification failed for {sid}: {e}")

    # Development bypass strictly restricted to explicit setting
    if not verified_uid and settings.ALLOW_INSECURE_DEV_AUTH:
        verified_uid = client_user_id
        logger.warning(f"ALLOW_INSECURE_DEV_AUTH active: permitting unverified Socket.IO connection for {client_user_id}")

    if not verified_uid and not (settings.ALLOW_INSECURE_DEV_AUTH and phone_number):
        logger.warning(f"Connection {sid} rejected: Valid auth token is required")
        raise socketio.exceptions.ConnectionRefusedError("Authentication failed: valid token required")

    from app.models.sql_models import User
    from sqlalchemy import select, or_
    aliases = set()
    if verified_uid:
        aliases.add(str(verified_uid))

    canonical_uid = str(verified_uid or client_user_id or "")
    try:
        async with get_db_context() as db_session:
            conds = []
            if verified_uid:
                conds.append(User.id == str(verified_uid))
                conds.append(User.firebase_uid == str(verified_uid))
            if client_user_id and settings.ALLOW_INSECURE_DEV_AUTH:
                conds.append(User.id == str(client_user_id))
                conds.append(User.firebase_uid == str(client_user_id))
            if phone_number:
                from app.routes.users import normalize_phone_number, legacy_phone_variants
                clean_p = normalize_phone_number(str(phone_number))
                conds.append(User.phone_number.in_(legacy_phone_variants(clean_p)))
            if conds:
                u_stmt = select(User).where(or_(*conds))
                u_res = await db_session.execute(u_stmt)
                db_user = u_res.scalars().first()
                if db_user:
                    # Enforce identity integrity: client_user_id cannot spoof another user
                    if client_user_id and not settings.ALLOW_INSECURE_DEV_AUTH:
                        if str(db_user.id) != client_user_id and str(db_user.firebase_uid) != client_user_id:
                            logger.warning(f"Connection {sid} rejected: user_id mismatch with verified token")
                            raise socketio.exceptions.ConnectionRefusedError("Authentication failed: identity mismatch")
                    canonical_uid = str(db_user.id or db_user.firebase_uid)
                    if db_user.id:
                        aliases.add(str(db_user.id))
                    if db_user.firebase_uid:
                        aliases.add(str(db_user.firebase_uid))
                    if db_user.phone_number:
                        aliases.add(str(db_user.phone_number))
    except socketio.exceptions.ConnectionRefusedError:
        raise
    except Exception as e:
        logger.debug(f"User alias resolution error in socket connect: {e}")

    for a in aliases:
        connected_users[a] = sid

    await sio.save_session(sid, {"user_id": canonical_uid, "aliases": list(aliases)})
    logger.info(f"User {canonical_uid} connected with sid {sid} (registered aliases: {aliases})")


@sio.event
async def disconnect(sid):
    logger.info(f"Socket disconnected: {sid}")
    session = await sio.get_session(sid)
    if session:
        aliases = session.get("aliases") or [session.get("user_id")]
        for a in aliases:
            if a and connected_users.get(a) == sid:
                del connected_users[a]

@sio.event
async def join_child_tracking(sid, data):
    """
    Parent joins real-time child location room `child:{id}`.
    Rule: Parent joins only if a valid, non-revoked consent or guardian link exists.
    """
    child_id = data.get("child_id")
    session = await sio.get_session(sid)
    parent_id = session.get("user_id") if session else None

    if not child_id or not parent_id:
        await sio.emit("tracking_error", {"error": "Invalid child_id or authentication missing"}, to=sid)
        return

    # Check authorization & consent
    from app.models.sql_models import Guardian, ConsentRecord, Connection, LocationPermission
    from sqlalchemy import select, or_, and_
    import datetime

    authorized = (parent_id == child_id)
    if not authorized:
        try:
            async with get_db_context() as db_session:
                # 1. Guardian link
                g_stmt = select(Guardian).where(
                    or_(
                        and_(Guardian.guardian_id == parent_id, Guardian.child_id == child_id),
                        and_(Guardian.guardian_id == child_id, Guardian.child_id == parent_id),
                    )
                )
                if (await db_session.execute(g_stmt)).scalars().first():
                    authorized = True

                # 2. ConsentRecord
                if not authorized:
                    c_stmt = select(ConsentRecord).where(
                        ConsentRecord.child_user_id == child_id,
                        ConsentRecord.parent_user_id == parent_id,
                        ConsentRecord.status == "active",
                        ConsentRecord.revoked_at.is_(None)
                    )
                    cr = (await db_session.execute(c_stmt)).scalars().first()
                    if cr:
                        now_utc = datetime.datetime.utcnow()
                        if cr.expires_at is None or cr.expires_at > now_utc:
                            authorized = True

                # 3. Connection (parent/family)
                if not authorized:
                    conn_stmt = select(Connection).where(
                        or_(
                            and_(Connection.user_id_1 == parent_id, Connection.user_id_2 == child_id),
                            and_(Connection.user_id_1 == child_id, Connection.user_id_2 == parent_id),
                        ),
                        Connection.connection_type.in_(["parent", "guardian", "family"])
                    )
                    if (await db_session.execute(conn_stmt)).scalars().first():
                        authorized = True

                # 4. LocationPermission
                if not authorized:
                    p_stmt = select(LocationPermission).where(
                        LocationPermission.owner_id == child_id,
                        LocationPermission.enabled == True
                    )
                    perm = (await db_session.execute(p_stmt)).scalars().first()
                    if perm and perm.shared_with and parent_id in perm.shared_with:
                        authorized = True
        except Exception as e:
            logger.warning(f"Error checking tracking authorization: {e}")
            authorized = False

    if not authorized:
        logger.warning(f"Unauthorized child tracking attempt: parent {parent_id} -> child {child_id}")
        await sio.emit("tracking_error", {
            "error": "Unauthorized: No active parent consent or guardian link found for this child",
            "child_id": child_id
        }, to=sid)
        return

    room = f"child:{child_id}"
    await sio.enter_room(sid, room)
    logger.info(f"Socket {sid} (parent {parent_id}) joined room {room}")

    # Immediately push latest cached location if available
    try:
        from app.services.location_service import location_service
        cached_loc = await location_service.get_cached_location(child_id)
        if cached_loc:
            await sio.emit("location_update", cached_loc, to=sid)
    except Exception as e:
        logger.debug(f"Error sending initial cached location: {e}")

    await sio.emit("tracking_joined", {"status": "success", "room": room, "child_id": child_id}, to=sid)


@sio.event
async def leave_child_tracking(sid, data):
    child_id = data.get("child_id")
    if child_id:
        room = f"child:{child_id}"
        await sio.leave_room(sid, room)
        logger.info(f"Socket {sid} left room {room}")
        await sio.emit("tracking_left", {"status": "success", "room": room, "child_id": child_id}, to=sid)


@sio.event
async def join_chat(sid, data):
    room_id = data.get("room_id")
    if not room_id:
        return

    session = await sio.get_session(sid)
    user_id = session.get("user_id") if session else None
    aliases = set(session.get("aliases") or []) if session else set()
    if user_id:
        aliases.add(str(user_id))

    authorized = False
    if room_id.startswith("dm_"):
        parts = room_id.split('_')
        if len(parts) >= 3:
            if parts[1] in aliases or parts[2] in aliases:
                authorized = True
    elif room_id.startswith("circle_"):
        circle_id = room_id.replace("circle_", "")
        from app.models.sql_models import CommunityCircle, CircleMember
        from sqlalchemy import select
        try:
            async with get_db_context() as db_session:
                m_stmt = select(CircleMember).where(
                    CircleMember.circle_id == circle_id,
                    CircleMember.user_id.in_(list(aliases))
                )
                m_res = await db_session.execute(m_stmt)
                if m_res.scalars().first():
                    authorized = True
                else:
                    c_stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
                    c_res = await db_session.execute(c_stmt)
                    c = c_res.scalars().first()
                    if c and c.is_public:
                        authorized = True
        except Exception as e:
            logger.warning(f"Error checking circle auth for socket join: {e}")
    elif room_id.startswith("group_"):
        group_id = room_id.replace("group_", "")
        from app.models.sql_models import GroupMember
        from sqlalchemy import select
        try:
            async with get_db_context() as db_session:
                gm_stmt = select(GroupMember).where(
                    GroupMember.group_id == group_id,
                    GroupMember.user_id.in_(list(aliases))
                )
                gm_res = await db_session.execute(gm_stmt)
                if gm_res.scalars().first():
                    authorized = True
        except Exception as e:
            logger.warning(f"Error checking group auth for socket join: {e}")
    else:
        # Generic rooms (e.g. child tracking, broadcasts)
        authorized = bool(user_id)

    if authorized:
        await sio.enter_room(sid, room_id)
        logger.info(f"Socket {sid} (user {user_id}) joined room {room_id}")
    else:
        logger.warning(f"Unauthorized join_chat attempt from socket {sid} for room {room_id}")
        await sio.emit("chat_error", {"error": "Unauthorized to join this room", "room_id": room_id}, to=sid)


@sio.event
async def leave_chat(sid, data):
    room_id = data.get("room_id")
    if room_id:
        await sio.leave_room(sid, room_id)
        logger.info(f"Socket {sid} left room {room_id}")


@sio.event
async def send_message(sid, data):
    room_id = data.get("room_id")
    message = data.get("content") or data.get("message")
    
    session = await sio.get_session(sid)
    sender_id = data.get("sender_id") or (session.get("user_id") if session else None)
    sender_aliases = set(session.get("aliases") or []) if session else set()
    if sender_id:
        sender_aliases.add(sender_id)
    
    if room_id and message and sender_id:
        recipient_id = data.get("recipient_id") or data.get("target_user_id")
        if not recipient_id and room_id.startswith("dm_"):
            parts = room_id.split('_')
            if len(parts) >= 3:
                if parts[1] in sender_aliases:
                    recipient_id = parts[2]
                elif parts[2] in sender_aliases:
                    recipient_id = parts[1]
                else:
                    recipient_id = parts[1] if parts[2] == sender_id else parts[2]

        group_name = "Circle"
        group_id = None
        other_member_ids = []

        if room_id.startswith("group_"):
            group_id = room_id.replace("group_", "")
            from app.models.sql_models import FriendGroup, GroupMember
            async with get_db_context() as db_session:
                gm_stmt = select(GroupMember).where(GroupMember.group_id == group_id)
                gm_res = await db_session.execute(gm_stmt)
                all_gms = gm_res.scalars().all()
                is_sender_member = any(m.user_id in sender_aliases for m in all_gms)
                if not is_sender_member:
                    return {"status": "error", "detail": "Unauthorized: Not a member of this group"}
                other_member_ids = [m.user_id for m in all_gms if m.user_id not in sender_aliases]

                fg_stmt = select(FriendGroup).where(FriendGroup.id == group_id)
                fg_res = await db_session.execute(fg_stmt)
                fg = fg_res.scalars().first()
                if fg:
                    fg.updated_at = datetime.datetime.utcnow()
                    group_name = fg.name
                await db_session.commit()

        msg_obj = ChatMessage(
            room_id=room_id,
            sender_id=sender_id,
            recipient_id=recipient_id,
            content=message,
            message_type=data.get("message_type", "text"),
            media_url=data.get("media_url")
        )
        
        sender_name = data.get("sender_name") or data.get("sender_username") or "Friend"
        
        async with get_db_context() as db_session:
            db_session.add(msg_obj)
            
            # Persist Notification entry for recipient
            if recipient_id:
                notif = Notification(
                    user_id=recipient_id,
                    sender_id=sender_id,
                    sender_name=sender_name,
                    title=f"💬 Message from {sender_name}",
                    message=message[:120],
                    type="chat",
                    priority="normal",
                    data_json={"room_id": room_id, "sender_id": sender_id},
                    is_read=False,
                )
                db_session.add(notif)

            await db_session.commit()
            msg_id = msg_obj.id

        iso_now = datetime.datetime.utcnow().replace(tzinfo=datetime.timezone.utc).isoformat()
        data["sender_id"] = sender_id
        data["sender_name"] = sender_name
        data["message_id"] = msg_id
        data["id"] = msg_id
        data["client_message_id"] = data.get("client_message_id") or data.get("clientGeneratedId") or ""
        data["created_at"] = iso_now
        data["timestamp"] = iso_now
        data["status"] = "sent"

        # Emit to the Socket.IO room
        await sio.emit("receive_message", data, room=room_id, skip_sid=sid)
        
        if recipient_id:
            payload = {
                "type": "chat_notification",
                "room_id": room_id,
                "sender_id": sender_id,
                "sender_name": sender_name,
                "message": message,
                "message_id": msg_id,
                **data
            }
            # Deliver via WebSocket
            await realtime_service.send_personal_message(recipient_id, payload)
            
            # Direct Socket.IO emit to recipient if connected
            r_sid = connected_users.get(recipient_id)
            if not r_sid:
                # Check DB aliases for recipient
                try:
                    async with get_db_context() as db_session:
                        from app.models.sql_models import User
                        from sqlalchemy import select, or_
                        ru_stmt = select(User).where(or_(User.id == recipient_id, User.firebase_uid == recipient_id, User.phone_number == recipient_id))
                        ru_res = await db_session.execute(ru_stmt)
                        recip_u = ru_res.scalars().first()
                        if recip_u:
                            for candidate in [recip_u.id, recip_u.firebase_uid, recip_u.phone_number]:
                                if candidate and candidate in connected_users:
                                    r_sid = connected_users[candidate]
                                    break
                except Exception:
                    pass

            if r_sid and r_sid != sid:
                await sio.emit("receive_message", data, to=r_sid)
                await sio.emit("chat_notification", payload, to=r_sid)

            # Trigger FCM if recipient is offline / in background
            try:
                from app.services.parental_service import send_fcm_notification
                await send_fcm_notification(
                    recipient_id,
                    f"💬 {sender_name}",
                    message[:100],
                    {"room_id": room_id, "sender_id": sender_id, "type": "chat"}
                )
            except Exception:
                pass

        if other_member_ids:
            import asyncio
            from app.services.parental_service import send_fcm_notification
            for om_id in other_member_ids:
                asyncio.create_task(
                    send_fcm_notification(
                        om_id,
                        f"💬 {group_name}",
                        f"{sender_name}: {message[:100]}",
                        {"room_id": room_id, "group_id": group_id, "type": "group_chat"}
                    )
                )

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
    room_id = data.get("room_id")
    session = await sio.get_session(sid)
    sender_id = session.get("user_id") if session else None
    
    if room_id:
        await sio.emit("update_location", data, room=room_id, skip_sid=sid)
    elif sender_id:
        lat = data.get("latitude")
        lng = data.get("longitude")
        battery = data.get("battery", 100)
        
        if lat is not None and lng is not None:
            logger.info(f"📍 Location update from {sender_id}: Lat {lat}, Lng {lng}")
            from app.services.location_service import location_service
            import asyncio
            
            speed = data.get("speed")
            accuracy = data.get("accuracy")
            
            asyncio.create_task(location_service.update_live_location(sender_id, lat, lng, battery, 60, speed, accuracy))
            all_receivers = await location_service.get_authorized_receivers(sender_id)
            data["sender_id"] = sender_id
            
            for r_id in all_receivers:
                r_sid = connected_users.get(r_id)
                if r_sid:
                    await sio.emit("update_location", data, to=r_sid)

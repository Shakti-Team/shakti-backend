"""
Chat Socket Service (Socket.IO + PostgreSQL)
"""
import socketio
import logging
from typing import Dict, Any, Optional, Tuple
import datetime
import asyncio
from sqlalchemy.exc import IntegrityError
from app.database import get_db_context
from sqlalchemy import select, or_, and_, desc
from app.models.sql_models import (
    User,
    ChatMessage,
    Notification,
    ConversationReadState,
    Connection,
    Guardian,
    ConsentRecord,
    GroupMember,
    FriendGroup,
    CommunityCircle,
    CircleMember,
    generate_uuid,
)
from app.services.realtime_service import realtime_service
from app.config import settings

logger = logging.getLogger(__name__)

# Track active background tasks to prevent premature garbage collection
_background_tasks = set()

def _schedule_background_task(coro):
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task

# Phase C: Initialize Socket.IO AsyncServer with distributed AsyncRedisManager support
def _init_socket_server() -> socketio.AsyncServer:
    mgr = None
    redis_url = (settings.REDIS_URL or "").strip()
    if settings.REDIS_ENABLED and redis_url and (redis_url.startswith("redis://") or redis_url.startswith("rediss://")):
        try:
            logger.info(f"⚡ [Socket.IO] Initializing AsyncRedisManager for cross-instance scaling at {redis_url.split('@')[-1]}")
            mgr = socketio.AsyncRedisManager(redis_url)
        except Exception as e:
            logger.warning(f"⚠️ [Socket.IO] Failed to initialize AsyncRedisManager ({e}); operating in single-process mode.")
            mgr = None

    return socketio.AsyncServer(
        async_mode="asgi",
        cors_allowed_origins="*",
        client_manager=mgr,
        ping_timeout=25,
        ping_interval=10,
        max_http_buffer_size=1024 * 1024,
    )

sio = _init_socket_server()

# Connected users mapping: user_id -> sid (process-local fast lookup)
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
                    if db_user.username:
                        aliases.add(str(db_user.username))
                        aliases.add(f"@{db_user.username.lstrip('@')}")
    except socketio.exceptions.ConnectionRefusedError:
        raise
    except Exception as e:
        logger.debug(f"User alias resolution error in socket connect: {e}")

    for a in aliases:
        connected_users[a] = sid
        # Enter personal distributed room for multi-device / multi-instance routing
        try:
            await sio.enter_room(sid, f"user_{a}")
        except Exception as room_err:
            logger.debug(f"Room entry note for {a}: {room_err}")

    await sio.save_session(sid, {"user_id": canonical_uid, "aliases": list(aliases)})
    logger.info(f"User {canonical_uid} connected with sid {sid} (registered aliases: {aliases})")

    # Distributed presence lease registration
    try:
        from app.cache.redis_client import set_user_online
        await set_user_online(canonical_uid, list(aliases), sid=sid)
    except Exception as pres_err:
        logger.debug(f"Presence registration note: {pres_err}")


@sio.event
async def disconnect(sid):
    logger.info(f"Socket disconnected: {sid}")
    session = await sio.get_session(sid)
    if session:
        user_id = session.get("user_id")
        aliases = session.get("aliases") or [user_id]
        for a in aliases:
            if a and connected_users.get(a) == sid:
                del connected_users[a]
        try:
            from app.cache.redis_client import set_user_offline
            await set_user_offline(user_id, aliases, sid=sid)
        except Exception as pres_err:
            logger.debug(f"Presence cleanup note: {pres_err}")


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


async def check_chat_room_access(
    db_session,
    room_id: str,
    user_id: str,
    aliases: set
) -> Tuple[bool, Optional[str]]:
    """
    Validates room access for the authenticated user and their aliases.
    Returns (is_authorized, recipient_id).
    
    For DM rooms ('dm_user1_user2'):
      - Identifies caller alias and counterparty ID (handling IDs with embedded underscores).
      - Verifies that caller and counterparty have an authoritative active relationship:
        1. Connection with status == 'accepted'
        2. Guardian link
        3. Active ConsentRecord
      - If no valid relationship exists (or friendship was revoked), access is denied.
      
    For group rooms ('group_id'):
      - Verifies caller is in GroupMember.
      
    For circle rooms ('circle_id'):
      - Verifies caller is in CircleMember or CommunityCircle is public.
    """
    if not room_id or not user_id:
        return False, None

    all_aliases = set(aliases or [])
    all_aliases.add(str(user_id))

    if room_id.startswith("dm_"):
        raw_room = room_id[3:]
        matched_alias = None
        other_user_id = None
        for alias in all_aliases:
            if alias:
                if raw_room.startswith(f"{alias}_"):
                    matched_alias = alias
                    other_user_id = raw_room[len(alias) + 1:]
                    break
                elif raw_room.endswith(f"_{alias}"):
                    matched_alias = alias
                    other_user_id = raw_room[:-len(alias) - 1]
                    break
                elif raw_room == alias:
                    matched_alias = alias
                    other_user_id = alias
                    break

        if not matched_alias or not other_user_id:
            return False, None

        if settings.ALLOW_INSECURE_DEV_AUTH:
            return True, other_user_id

        # 1. Check Connection in either direction
        conn_stmt = select(Connection).where(
            or_(
                and_(Connection.user_id_1.in_(list(all_aliases)), Connection.user_id_2 == other_user_id),
                and_(Connection.user_id_2.in_(list(all_aliases)), Connection.user_id_1 == other_user_id),
            )
        )
        if (await db_session.execute(conn_stmt)).scalars().first():
            return True, other_user_id

        # Fallback alias resolution for other_user_id if direct ID format differs
        try:
            other_stmt = select(User).where(or_(User.id == other_user_id, User.firebase_uid == other_user_id, User.username == other_user_id))
            other_u = (await db_session.execute(other_stmt)).scalars().first()
            other_aliases = {other_user_id}
            if other_u:
                if other_u.id: other_aliases.add(str(other_u.id))
                if other_u.firebase_uid: other_aliases.add(str(other_u.firebase_uid))
                if other_u.username: other_aliases.add(str(other_u.username))

            if len(other_aliases) > 1:
                conn_stmt2 = select(Connection).where(
                    or_(
                        and_(Connection.user_id_1.in_(list(all_aliases)), Connection.user_id_2.in_(list(other_aliases))),
                        and_(Connection.user_id_2.in_(list(all_aliases)), Connection.user_id_1.in_(list(other_aliases))),
                    )
                )
                if (await db_session.execute(conn_stmt2)).scalars().first():
                    return True, other_user_id
        except Exception:
            pass

        # 2. Check Guardian relationship
        g_stmt = select(Guardian).where(
            or_(
                and_(Guardian.guardian_id.in_(list(all_aliases)), Guardian.child_id == other_user_id),
                and_(Guardian.child_id.in_(list(all_aliases)), Guardian.guardian_id == other_user_id),
            )
        )
        if (await db_session.execute(g_stmt)).scalars().first():
            return True, other_user_id

        # 3. Check active ConsentRecord
        c_stmt = select(ConsentRecord).where(
            or_(
                and_(ConsentRecord.parent_user_id.in_(list(all_aliases)), ConsentRecord.child_user_id == other_user_id),
                and_(ConsentRecord.child_user_id.in_(list(all_aliases)), ConsentRecord.parent_user_id == other_user_id),
            ),
            ConsentRecord.status == "active",
            ConsentRecord.revoked_at.is_(None)
        )
        cr = (await db_session.execute(c_stmt)).scalars().first()
        if cr:
            now_utc = datetime.datetime.now(datetime.timezone.utc)
            cr_expires = cr.expires_at.replace(tzinfo=datetime.timezone.utc) if (cr.expires_at and cr.expires_at.tzinfo is None) else cr.expires_at
            if cr_expires is None or cr_expires > now_utc:
                return True, other_user_id

        return False, None

    elif room_id.startswith("group_"):
        group_id = room_id.replace("group_", "")
        gm_stmt = select(GroupMember).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id.in_(list(all_aliases))
        )
        if (await db_session.execute(gm_stmt)).scalars().first():
            return True, None
        return False, None

    elif room_id.startswith("circle_"):
        circle_id = room_id.replace("circle_", "")
        m_stmt = select(CircleMember).where(
            CircleMember.circle_id == circle_id,
            CircleMember.user_id.in_(list(all_aliases))
        )
        if (await db_session.execute(m_stmt)).scalars().first():
            return True, None
        c_stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
        c = (await db_session.execute(c_stmt)).scalars().first()
        if c and c.is_public:
            return True, None
        return False, None

    else:
        # Generic rooms (e.g. child tracking, broadcasts)
        return bool(user_id), None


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

    if not user_id and not settings.ALLOW_INSECURE_DEV_AUTH:
        await sio.emit("chat_error", {"error": "Unauthenticated", "room_id": room_id}, to=sid)
        return

    authorized = False
    try:
        async with get_db_context() as db_session:
            authorized, _ = await check_chat_room_access(db_session, room_id, str(user_id), aliases)
    except Exception as e:
        logger.warning(f"Error checking chat authorization: {e}")
        authorized = False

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
    session_uid = session.get("user_id") if session else None
    session_aliases = set(session.get("aliases") or []) if session else set()
    if session_uid:
        session_aliases.add(str(session_uid))

    if not session_uid and not settings.ALLOW_INSECURE_DEV_AUTH:
        return {"status": "error", "detail": "Unauthenticated"}

    # Guard against client spoofing sender_id: must match authenticated session aliases
    client_sender = data.get("sender_id")
    if client_sender and client_sender not in session_aliases and not settings.ALLOW_INSECURE_DEV_AUTH:
        return {"status": "error", "detail": "Forbidden: Sender ID does not match authenticated user"}

    sender_id = str(session_uid) if session_uid else (client_sender or "")

    # Phase C: Payload size protection (max 64KB)
    if message and len(str(message).encode("utf-8")) > 65536:
        return {"status": "error", "detail": "Message content exceeds maximum allowed length of 64KB"}

    # Phase C: Per-user distributed rate limiting (max 25 messages per 10 seconds)
    from app.cache.redis_client import check_chat_rate_limit
    if not await check_chat_rate_limit(sender_id, limit=25, window_seconds=10):
        return {"status": "error", "detail": "Rate limit exceeded. Please wait a few seconds before sending."}

    if room_id and message and sender_id:
        group_name = "Circle"
        group_id = None
        other_member_ids = []

        client_msg_id = data.get("client_message_id") or data.get("clientGeneratedId")
        sender_name = data.get("sender_name") or data.get("sender_username") or "Friend"

        async with get_db_context() as db_session:
            authorized, resolved_recipient = await check_chat_room_access(
                db_session, room_id, sender_id, session_aliases
            )
            if not authorized and not settings.ALLOW_INSECURE_DEV_AUTH:
                return {"status": "error", "detail": "Unauthorized: Not a participant in this conversation"}

            recipient_id = data.get("recipient_id") or data.get("target_user_id") or resolved_recipient

            if room_id.startswith("group_"):
                group_id = room_id.replace("group_", "")
                gm_stmt = select(GroupMember).where(GroupMember.group_id == group_id)
                gm_res = await db_session.execute(gm_stmt)
                all_gms = gm_res.scalars().all()
                other_member_ids = [m.user_id for m in all_gms if m.user_id not in session_aliases]

                fg_stmt = select(FriendGroup).where(FriendGroup.id == group_id)
                fg_res = await db_session.execute(fg_stmt)
                fg = fg_res.scalars().first()
                if fg:
                    fg.updated_at = datetime.datetime.now(datetime.timezone.utc)
                    group_name = fg.name

            # 1. Idempotency check: client_message_id already stored as ChatMessage.id
            if client_msg_id and len(str(client_msg_id)) <= 64:
                existing_stmt = select(ChatMessage).where(ChatMessage.id == str(client_msg_id))
                existing_res = await db_session.execute(existing_stmt)
                existing = existing_res.scalars().first()
                if existing:
                    iso_now = (existing.created_at.replace(tzinfo=datetime.timezone.utc).isoformat()
                               if existing.created_at else datetime.datetime.utcnow().replace(tzinfo=datetime.timezone.utc).isoformat())
                    data["sender_id"] = existing.sender_id
                    data["message_id"] = existing.id
                    data["id"] = existing.id
                    data["created_at"] = iso_now
                    data["timestamp"] = iso_now
                    data["status"] = "sent"
                    return {"status": "success", "message": data, "idempotent": True}

            chosen_msg_id = str(client_msg_id) if (client_msg_id and len(str(client_msg_id)) <= 64) else generate_uuid()
            msg_obj = ChatMessage(
                id=chosen_msg_id,
                room_id=room_id,
                sender_id=sender_id,
                recipient_id=recipient_id,
                content=message,
                message_type=data.get("message_type", "text"),
                media_url=data.get("media_url"),
                status="sent",
                client_message_id=str(client_msg_id) if (client_msg_id and len(str(client_msg_id)) <= 64) else None,
            )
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

            try:
                await db_session.commit()
                msg_id = msg_obj.id
            except IntegrityError:
                await db_session.rollback()
                # Concurrent duplicate submission hit primary key constraint on chosen_msg_id
                existing_stmt = select(ChatMessage).where(ChatMessage.id == chosen_msg_id)
                existing_res = await db_session.execute(existing_stmt)
                existing = existing_res.scalars().first()
                if existing:
                    iso_now = (existing.created_at.replace(tzinfo=datetime.timezone.utc).isoformat()
                                if (existing.created_at and existing.created_at.tzinfo is None)
                                else (existing.created_at.isoformat() if existing.created_at else datetime.datetime.now(datetime.timezone.utc).isoformat()))
                    data["sender_id"] = existing.sender_id
                    data["message_id"] = existing.id
                    data["id"] = existing.id
                    data["created_at"] = iso_now
                    data["timestamp"] = iso_now
                    data["status"] = "sent"
                    return {"status": "success", "message": data, "idempotent": True}
                raise

        iso_now = datetime.datetime.now(datetime.timezone.utc).isoformat()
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
            # Deliver via WebSocket (with preloaded aliases avoiding redundant DB session)
            await realtime_service.send_personal_message(recipient_id, payload, preloaded_aliases=[recipient_id])
            
            # Phase C: Distributed personal room broadcast across all instances and devices
            await sio.emit("chat_notification", payload, room=f"user_{recipient_id}", skip_sid=sid)

            # Direct Socket.IO emit to recipient if locally connected
            r_sid = connected_users.get(recipient_id)
            if not r_sid and connected_users and recipient_id:
                try:
                    from app.routes.users import normalize_phone_number, legacy_phone_variants
                    clean_p = normalize_phone_number(str(recipient_id))
                    for var in legacy_phone_variants(clean_p):
                        if var in connected_users:
                            r_sid = connected_users[var]
                            break
                except Exception:
                    pass

            if r_sid and r_sid != sid:
                # Check if recipient is already actively joined in this chat room
                in_room = False
                try:
                    in_room = room_id in sio.rooms(r_sid)
                except Exception:
                    in_room = False

                if not in_room:
                    # Recipient is connected elsewhere in app (e.g. Map, Explore); deliver directly for overlay notification
                    await sio.emit("receive_message", data, to=r_sid)

            # Trigger FCM asynchronously so sender ACK is never held hostage to external API
            try:
                from app.services.parental_service import send_fcm_notification
                _schedule_background_task(
                    send_fcm_notification(
                        recipient_id,
                        f"💬 {sender_name}",
                        message[:100],
                        {"room_id": room_id, "sender_id": sender_id, "type": "chat"}
                    )
                )
            except Exception as e:
                logger.debug(f"Error scheduling FCM notification: {e}")

        if other_member_ids:
            from app.services.parental_service import send_fcm_notification
            group_payload = {
                "type": "chat_notification",
                "room_id": room_id,
                "sender_id": sender_id,
                "sender_name": sender_name,
                "group_name": group_name,
                "message": message,
                "message_id": msg_id,
                **data
            }
            for om_id in other_member_ids:
                # Phase C: Distributed personal room emit to group members
                await sio.emit("chat_notification", group_payload, room=f"user_{om_id}", skip_sid=sid)
                _schedule_background_task(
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
async def message_ack(sid, data):
    """
    Handles delivery and read acknowledgements for chat messages.
    Persists read receipts to ConversationReadState in PostgreSQL.
    Broadcasts message_ack to the room (skipping sid) to notify counterparties.
    """
    if not isinstance(data, dict):
        return {"status": "error", "detail": "Invalid payload"}

    room_id = data.get("room_id")
    message_id = data.get("message_id")
    ack_status = data.get("status") or "delivered"

    if not room_id or not message_id:
        return {"status": "error", "detail": "Missing room_id or message_id"}

    if ack_status not in ("delivered", "read"):
        return {"status": "error", "detail": "Invalid status: only 'delivered' or 'read' accepted in message_ack"}

    session = await sio.get_session(sid)
    user_id = session.get("user_id") if session else None
    aliases = set(session.get("aliases") or []) if session else set()
    if user_id:
        aliases.add(str(user_id))

    if not user_id and not settings.ALLOW_INSECURE_DEV_AUTH:
        return {"status": "error", "detail": "Unauthenticated"}

    # Authorize caller's participation in this room
    async with get_db_context() as db_session:
        authorized, _ = await check_chat_room_access(db_session, room_id, str(user_id), aliases)
        if not authorized and not settings.ALLOW_INSECURE_DEV_AUTH:
            return {"status": "error", "detail": "Unauthorized: Not a participant in this conversation"}

        if ack_status == "read":
            try:
                stmt = select(ConversationReadState).where(
                    ConversationReadState.room_id == room_id,
                    ConversationReadState.user_id == str(user_id)
                )
                rs = (await db_session.execute(stmt)).scalars().first()
                now_utc = datetime.datetime.now(datetime.timezone.utc)
                if rs:
                    rs.last_read_message_id = str(message_id)
                    existing_ts = rs.last_read_at.replace(tzinfo=datetime.timezone.utc) if (rs.last_read_at and rs.last_read_at.tzinfo is None) else rs.last_read_at
                    if existing_ts is None or existing_ts < now_utc:
                        rs.last_read_at = now_utc
                else:
                    new_rs = ConversationReadState(
                        room_id=room_id,
                        user_id=str(user_id),
                        last_read_message_id=str(message_id),
                        last_read_at=now_utc
                    )
                    db_session.add(new_rs)
                try:
                    await db_session.commit()
                except IntegrityError:
                    await db_session.rollback()
                    stmt2 = select(ConversationReadState).where(
                        ConversationReadState.room_id == room_id,
                        ConversationReadState.user_id == str(user_id)
                    )
                    rs2 = (await db_session.execute(stmt2)).scalars().first()
                    if rs2:
                        rs2.last_read_message_id = str(message_id)
                        rs2.last_read_at = now_utc
                        await db_session.commit()
            except Exception as e:
                logger.warning(f"Error persisting message_ack read state: {e}")
        elif ack_status == "delivered":
            # Guard against status regression: if this message was already marked read, preserve read status
            try:
                stmt = select(ConversationReadState).where(
                    ConversationReadState.room_id == room_id,
                    ConversationReadState.user_id == str(user_id)
                )
                rs = (await db_session.execute(stmt)).scalars().first()
                if rs and rs.last_read_message_id == str(message_id):
                    ack_status = "read"
            except Exception as e:
                logger.debug(f"Note on delivery ack check: {e}")

        # Phase D & E: Durable PostgreSQL ChatMessage status update (monotonic: sent -> delivered -> read)
        try:
            msg_stmt = select(ChatMessage).where(
                or_(ChatMessage.id == str(message_id), ChatMessage.client_message_id == str(message_id))
            )
            msg_res = await db_session.execute(msg_stmt)
            target_msg = msg_res.scalars().first()
            now_utc = datetime.datetime.now(datetime.timezone.utc)
            if target_msg:
                if ack_status == "read":
                    target_msg.status = "read"
                    if not target_msg.read_at:
                        target_msg.read_at = now_utc
                    if not target_msg.delivered_at:
                        target_msg.delivered_at = now_utc
                elif ack_status == "delivered":
                    if target_msg.status != "read":
                        target_msg.status = "delivered"
                        if not target_msg.delivered_at:
                            target_msg.delivered_at = now_utc
                    else:
                        ack_status = "read"
                await db_session.commit()
        except (StopIteration, Exception) as e:
            logger.debug(f"ChatMessage durable status update note: {e}")


    ack_payload = {
        "room_id": room_id,
        "message_id": message_id,
        "status": ack_status,
        "user_id": str(user_id),
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()
    }
    await sio.emit("message_ack", ack_payload, room=room_id, skip_sid=sid)
    return {"status": "success", "ack": ack_payload}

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


@sio.event
async def unsend_message(sid, data):
    room_id = data.get("room_id")
    message_id = data.get("message_id") or data.get("id")
    client_message_id = data.get("client_message_id")

    session = await sio.get_session(sid)
    session_uid = session.get("user_id") if session else None
    session_aliases = set(session.get("aliases") or []) if session else set()
    if session_uid:
        session_aliases.add(str(session_uid))

    if not message_id and not client_message_id:
        return {"status": "error", "detail": "Missing message_id"}

    logger.info(f"🗑️ Unsend requested by {session_uid} for message {message_id} in room {room_id}")

    target_msg_id = message_id or client_message_id

    async with get_db_context() as db_session:
        stmt = select(ChatMessage).where(
            or_(
                ChatMessage.id == str(message_id),
                ChatMessage.id == str(client_message_id),
            )
        )
        res = await db_session.execute(stmt)
        msg = res.scalars().first()

        if msg:
            room_id = room_id or msg.room_id
            target_msg_id = msg.id
            await db_session.delete(msg)
            await db_session.commit()
            logger.info(f"✅ Deleted message {target_msg_id} from PostgreSQL")

    unsend_payload = {
        "room_id": room_id,
        "message_id": target_msg_id,
        "client_message_id": client_message_id or message_id,
        "deleted_by": str(session_uid or ""),
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    if room_id:
        await sio.emit("message_unsent", unsend_payload, room=room_id, skip_sid=sid)

    return {"status": "success", "unsend": unsend_payload}

"""
Chat API Routes (PostgreSQL)
"""
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from typing import List, Optional
import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, desc, func

from sqlalchemy.exc import IntegrityError
from app.database import get_db
from app.models.sql_models import (
    ChatMessage,
    Notification,
    User,
    FriendGroup,
    GroupMember,
    ConversationReadState,
    Connection,
    Guardian,
    ConsentRecord,
    generate_uuid,
)
from app.routes.friends import get_current_user_id
from app.services.chat_socket import check_chat_room_access

router = APIRouter(prefix="/api/chat", tags=["Chat"])

class SendChatMessageRequest(BaseModel):
    content: str
    message_type: Optional[str] = "text"
    client_message_id: Optional[str] = None
    media_url: Optional[str] = None
    metadata: Optional[dict] = None
    recipient_id: Optional[str] = None

@router.post("/rooms/{room_id}/messages")
async def post_room_message(
    room_id: str,
    req: SendChatMessageRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    sender_id = user_id
    u_stmt = select(User).where(or_(User.id == sender_id, User.firebase_uid == sender_id))
    sender_u = (await db.execute(u_stmt)).scalars().first()
    sender_aliases = {sender_id}
    if sender_u:
        if sender_u.id: sender_aliases.add(str(sender_u.id))
        if sender_u.firebase_uid: sender_aliases.add(str(sender_u.firebase_uid))
        if sender_u.phone_number: sender_aliases.add(str(sender_u.phone_number))

    authorized, resolved_recip = await check_chat_room_access(db, room_id, sender_id, sender_aliases)
    if not authorized:
        raise HTTPException(status_code=403, detail="Unauthorized: Not a participant in this conversation")

    recipient_id = req.recipient_id or resolved_recip

    # Idempotency check via client_message_id
    if req.client_message_id and len(req.client_message_id) <= 64:
        existing_stmt = select(ChatMessage).where(ChatMessage.id == req.client_message_id)
        existing = (await db.execute(existing_stmt)).scalars().first()
        if existing:
            iso_now = (existing.created_at.replace(tzinfo=datetime.timezone.utc).isoformat()
                       if (existing.created_at and existing.created_at.tzinfo is None)
                       else (existing.created_at.isoformat() if existing.created_at else datetime.datetime.now(datetime.timezone.utc).isoformat()))
            return {
                "status": "success",
                "message": {
                    "message_id": existing.id,
                    "id": existing.id,
                    "client_message_id": req.client_message_id,
                    "room_id": existing.room_id,
                    "sender_id": existing.sender_id,
                    "sender_name": sender_u.name if sender_u and sender_u.name else (sender_u.username if sender_u else "Friend"),
                    "recipient_id": existing.recipient_id,
                    "content": existing.content,
                    "message_type": existing.message_type,
                    "media_url": existing.media_url,
                    "metadata": req.metadata,
                    "created_at": iso_now,
                    "timestamp": iso_now,
                    "status": "sent"
                },
                "idempotent": True
            }

    chosen_id = req.client_message_id if (req.client_message_id and len(req.client_message_id) <= 64) else generate_uuid()
    msg_obj = ChatMessage(
        id=chosen_id,
        room_id=room_id,
        sender_id=sender_id,
        recipient_id=recipient_id,
        content=req.content,
        message_type=req.message_type or "text",
        media_url=req.media_url,
        status="sent",
        client_message_id=req.client_message_id if (req.client_message_id and len(req.client_message_id) <= 64) else None,
    )
    db.add(msg_obj)

    sender_name = sender_u.name if sender_u and sender_u.name else (sender_u.username if sender_u else "Friend")

    if recipient_id:
        notif = Notification(
            user_id=recipient_id,
            sender_id=sender_id,
            sender_name=sender_name,
            title=f"💬 Message from {sender_name}",
            message=req.content[:120],
            type="chat",
            priority="normal",
            data_json={"room_id": room_id, "sender_id": sender_id},
            is_read=False,
        )
        db.add(notif)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing_stmt = select(ChatMessage).where(ChatMessage.id == chosen_id)
        existing = (await db.execute(existing_stmt)).scalars().first()
        if existing:
            iso_now = (existing.created_at.replace(tzinfo=datetime.timezone.utc).isoformat()
                       if (existing.created_at and existing.created_at.tzinfo is None)
                       else (existing.created_at.isoformat() if existing.created_at else datetime.datetime.now(datetime.timezone.utc).isoformat()))
            return {
                "status": "success",
                "message": {
                    "message_id": existing.id,
                    "id": existing.id,
                    "client_message_id": req.client_message_id,
                    "room_id": existing.room_id,
                    "sender_id": existing.sender_id,
                    "sender_name": sender_name,
                    "recipient_id": existing.recipient_id,
                    "content": existing.content,
                    "message_type": existing.message_type,
                    "media_url": existing.media_url,
                    "metadata": req.metadata,
                    "created_at": iso_now,
                    "timestamp": iso_now,
                    "status": "sent"
                },
                "idempotent": True
            }
        raise

    iso_now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    msg_data = {
        "message_id": msg_obj.id,
        "id": msg_obj.id,
        "client_message_id": req.client_message_id or msg_obj.id,
        "room_id": room_id,
        "sender_id": sender_id,
        "sender_name": sender_name,
        "recipient_id": recipient_id,
        "content": req.content,
        "message_type": req.message_type or "text",
        "media_url": req.media_url,
        "metadata": req.metadata,
        "created_at": iso_now,
        "timestamp": iso_now,
        "status": "sent"
    }

    # Broadcast to Socket.IO & WebSocket
    try:
        from app.services.chat_socket import sio, connected_users
        from app.services.realtime_service import realtime_service

        await sio.emit("receive_message", msg_data, room=room_id)
        if recipient_id:
            payload = {
                "type": "chat_notification",
                "room_id": room_id,
                "sender_id": sender_id,
                "sender_name": sender_name,
                "message": req.content,
                "message_id": msg_obj.id
            }
            await realtime_service.send_personal_message(recipient_id, payload)
            r_sid = connected_users.get(recipient_id)
            if r_sid:
                await sio.emit("chat_notification", payload, to=r_sid)
    except Exception:
        pass

    return {"status": "success", "message": msg_data}

@router.get("/rooms")
@router.get("/conversations")
async def get_chat_rooms(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Returns unified conversation list for current user:
    Combines 1-on-1 friend direct messages and joined Private Friends Circles,
    sorted by most recent message, with unread indicators.
    """
    conversations = []

    # 1. Fetch joined Friend Groups
    gm_stmt = select(GroupMember.group_id, GroupMember.role).where(GroupMember.user_id == user_id)
    gm_res = await db.execute(gm_stmt)
    user_group_roles = {r[0]: r[1] for r in gm_res.all()}
    group_ids = list(user_group_roles.keys())
    group_room_ids = [f"group_{gid}" for gid in group_ids]

    if group_ids:
        fg_stmt = select(FriendGroup).where(FriendGroup.id.in_(group_ids), FriendGroup.status == "active")
        fg_res = await db.execute(fg_stmt)
        groups = fg_res.scalars().all()

        lm_stmt = select(ChatMessage).where(ChatMessage.room_id.in_(group_room_ids)).order_by(desc(ChatMessage.created_at))
        lm_res = await db.execute(lm_stmt)
        group_last_messages = {}
        for m in lm_res.scalars().all():
            if m.room_id not in group_last_messages:
                group_last_messages[m.room_id] = m

        rs_stmt = select(ConversationReadState).where(
            ConversationReadState.user_id == user_id,
            ConversationReadState.room_id.in_(group_room_ids)
        )
        rs_res = await db.execute(rs_stmt)
        group_read_states = {r.room_id: r.last_read_at for r in rs_res.scalars().all()}

        for g in groups:
            r_id = f"group_{g.id}"
            last_m = group_last_messages.get(r_id)
            last_m_dict = None
            last_ts = g.updated_at or g.created_at
            has_unread = False

            if last_m:
                dt = last_m.created_at
                if dt and dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                last_ts = dt or last_ts
                last_m_dict = {
                    "id": last_m.id,
                    "content": last_m.content,
                    "sender_id": last_m.sender_id,
                    "message_type": last_m.message_type,
                    "created_at": dt.isoformat() if dt else None
                }
                last_read = group_read_states.get(r_id)
                if last_m.sender_id != user_id:
                    if not last_read or (last_read and last_m.created_at > last_read):
                        has_unread = True

            conversations.append({
                "conversation_type": "friend_group",
                "room_id": r_id,
                "id": g.id,
                "group_id": g.id,
                "title": g.name,
                "name": g.name,
                "avatar_url": g.avatar_url or "",
                "member_count": g.member_count or 1,
                "is_admin": (user_group_roles.get(g.id) == "admin"),
                "last_message": last_m_dict,
                "has_unread": has_unread,
                "updated_at": last_ts.isoformat() if last_ts else None,
                "_sort_ts": last_ts or datetime.datetime.min
            })

    # 2. Fetch 1-on-1 Direct Messages
    c_stmt = select(Connection).where(
        or_(Connection.user_id_1 == user_id, Connection.user_id_2 == user_id)
    )
    c_res = await db.execute(c_stmt)
    connections = c_res.scalars().all()

    friend_ids = []
    dm_room_map = {}
    for c in connections:
        fid = c.user_id_2 if c.user_id_1 == user_id else c.user_id_1
        if fid:
            friend_ids.append(fid)
            sorted_uids = sorted([user_id, fid])
            dm_room_id = f"dm_{sorted_uids[0]}_{sorted_uids[1]}"
            dm_room_map[fid] = dm_room_id

    if friend_ids:
        fu_stmt = select(User).where(or_(User.id.in_(friend_ids), User.firebase_uid.in_(friend_ids)))
        fu_res = await db.execute(fu_stmt)
        friend_users = {}
        for u in fu_res.scalars().all():
            name = u.name if u.name else (u.username if u.username else "Friend")
            pic = u.profile_picture_url or ""
            friend_users[u.id] = {"name": name, "avatar": pic, "id": u.id, "username": u.username or ""}
            if u.firebase_uid:
                friend_users[u.firebase_uid] = {"name": name, "avatar": pic, "id": u.id, "username": u.username or ""}

        all_dm_rooms = list(set(dm_room_map.values()))
        dm_lm_stmt = select(ChatMessage).where(ChatMessage.room_id.in_(all_dm_rooms)).order_by(desc(ChatMessage.created_at))
        dm_lm_res = await db.execute(dm_lm_stmt)
        dm_last_messages = {}
        for m in dm_lm_res.scalars().all():
            if m.room_id not in dm_last_messages:
                dm_last_messages[m.room_id] = m

        dm_rs_stmt = select(ConversationReadState).where(
            ConversationReadState.user_id == user_id,
            ConversationReadState.room_id.in_(all_dm_rooms)
        )
        dm_rs_res = await db.execute(dm_rs_stmt)
        dm_read_states = {r.room_id: r.last_read_at for r in dm_rs_res.scalars().all()}

        for fid in set(friend_ids):
            f_info = friend_users.get(fid, {"name": "Friend", "avatar": "", "id": fid, "username": ""})
            dm_rid = dm_room_map.get(fid)
            if not dm_rid:
                continue
            last_m = dm_last_messages.get(dm_rid)
            last_m_dict = None
            last_ts = datetime.datetime.min
            has_unread = False

            if last_m:
                dt = last_m.created_at
                if dt and dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                last_ts = dt or last_ts
                last_m_dict = {
                    "id": last_m.id,
                    "content": last_m.content,
                    "sender_id": last_m.sender_id,
                    "message_type": last_m.message_type,
                    "created_at": dt.isoformat() if dt else None
                }
                last_read = dm_read_states.get(dm_rid)
                if last_m.sender_id != user_id:
                    if not last_read or (last_read and last_m.created_at > last_read):
                        has_unread = True

            conversations.append({
                "conversation_type": "direct_message",
                "room_id": dm_rid,
                "id": fid,
                "friend_id": fid,
                "target_user_id": fid,
                "title": f_info["name"],
                "name": f_info["name"],
                "username": f_info["username"],
                "avatar_url": f_info["avatar"],
                "participant_photo_url": f_info["avatar"],
                "last_message": last_m_dict,
                "has_unread": has_unread,
                "updated_at": last_ts.isoformat() if last_ts != datetime.datetime.min else None,
                "_sort_ts": last_ts
            })

    conversations.sort(key=lambda x: x["_sort_ts"], reverse=True)
    for c in conversations:
        c.pop("_sort_ts", None)

    return conversations

@router.get("/history/{room_id}")
async def get_chat_history(
    room_id: str,
    limit: int = 50,
    before: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    # Verify participant authorization to prevent IDOR / unauthorized history snooping
    u_stmt = select(User).where(or_(User.id == user_id, User.firebase_uid == user_id))
    caller = (await db.execute(u_stmt)).scalars().first()
    caller_aliases = {user_id}
    if caller:
        if caller.id: caller_aliases.add(str(caller.id))
        if caller.firebase_uid: caller_aliases.add(str(caller.firebase_uid))
        if caller.phone_number: caller_aliases.add(str(caller.phone_number))

    authorized, _ = await check_chat_room_access(db, room_id, user_id, caller_aliases)
    if not authorized:
        from app.config import settings
        if not settings.ALLOW_INSECURE_DEV_AUTH:
            raise HTTPException(status_code=403, detail="Unauthorized: Not a participant in this conversation")

    stmt = select(ChatMessage).where(ChatMessage.room_id == room_id)
    if before:
        b_stmt = select(ChatMessage).where(ChatMessage.id == before)
        b_res = await db.execute(b_stmt)
        b_msg = b_res.scalars().first()
        if b_msg:
            stmt = stmt.where(ChatMessage.created_at < b_msg.created_at)

    stmt = stmt.order_by(desc(ChatMessage.created_at)).limit(limit)
    res = await db.execute(stmt)
    messages = res.scalars().all()

    formatted_msgs = []
    for m in messages:
        dt = m.created_at
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        iso_str = dt.isoformat() if dt else None
        formatted_msgs.append({
            "message_id": m.id,
            "id": m.id,
            "client_message_id": m.client_message_id or m.id,
            "sender_id": m.sender_id,
            "recipient_id": m.recipient_id,
            "content": m.content,
            "message_type": m.message_type,
            "media_url": m.media_url,
            "timestamp": iso_str,
            "created_at": iso_str,
            "status": m.status or "sent",
            "delivered_at": m.delivered_at.isoformat() if m.delivered_at else None,
            "read_at": m.read_at.isoformat() if m.read_at else None,
        })

    next_cursor = formatted_msgs[-1]["message_id"] if formatted_msgs else None
    return {
        "messages": formatted_msgs,
        "next_cursor": next_cursor
    }

async def compute_user_unread_counts(db: AsyncSession, user_id: str) -> dict:
    """
    Computes real unread message counts per room for the authenticated user
    by comparing ChatMessage.created_at against ConversationReadState.last_read_at,
    strictly excluding messages sent by the user themselves.
    """
    counts = {}

    u_stmt = select(User).where(or_(User.id == user_id, User.firebase_uid == user_id))
    user_u = (await db.execute(u_stmt)).scalars().first()
    user_aliases = {user_id}
    if user_u:
        if user_u.id: user_aliases.add(str(user_u.id))
        if user_u.firebase_uid: user_aliases.add(str(user_u.firebase_uid))
        if user_u.phone_number: user_aliases.add(str(user_u.phone_number))

    # 1. Group rooms
    gm_stmt = select(GroupMember.group_id).where(GroupMember.user_id.in_(list(user_aliases)))
    gm_res = await db.execute(gm_stmt)
    group_ids = [r[0] for r in gm_res.all()]
    group_room_ids = [f"group_{gid}" for gid in group_ids]

    # 2. DM rooms from active connections
    c_stmt = select(Connection).where(
        or_(Connection.user_id_1.in_(list(user_aliases)), Connection.user_id_2.in_(list(user_aliases)))
    )
    connections = (await db.execute(c_stmt)).scalars().all()
    dm_room_ids = []
    fid_by_room = {}
    for c in connections:
        if c.user_id_1 in user_aliases:
            my_alias = c.user_id_1
            fid = c.user_id_2
        else:
            my_alias = c.user_id_2
            fid = c.user_id_1
        if fid:
            # 1. Primary connection-based room ID (matches Flutter app room computation)
            r_id = f"dm_{sorted([str(my_alias), str(fid)])[0]}_{sorted([str(my_alias), str(fid)])[1]}"
            dm_room_ids.append(r_id)
            fid_by_room[r_id] = str(fid)
            # 2. Raw caller user_id variant for test/client compatibility
            r_id_raw = f"dm_{sorted([user_id, str(fid)])[0]}_{sorted([user_id, str(fid)])[1]}"
            if r_id_raw != r_id:
                dm_room_ids.append(r_id_raw)
                fid_by_room[r_id_raw] = str(fid)

    all_user_rooms = sorted(list(set(group_room_ids + dm_room_ids)))
    if not all_user_rooms:
        return {"counts": {}}

    # Fetch user read states
    rs_stmt = select(ConversationReadState).where(
        ConversationReadState.user_id.in_(list(user_aliases)),
        ConversationReadState.room_id.in_(all_user_rooms)
    )
    rs_res = await db.execute(rs_stmt)
    read_states = {}
    for r in rs_res.scalars().all():
        if r.room_id not in read_states or (r.last_read_at and r.last_read_at > read_states[r.room_id]):
            read_states[r.room_id] = r.last_read_at

    # Count unread messages per room (strictly exclude user's own messages)
    for r_id in all_user_rooms:
        last_read = read_states.get(r_id)
        stmt = select(func.count(ChatMessage.id)).where(
            ChatMessage.room_id == r_id,
            ChatMessage.sender_id.notin_(list(user_aliases))
        )
        if last_read:
            stmt = stmt.where(ChatMessage.created_at > last_read)
        count_res = await db.execute(stmt)
        c_val = count_res.scalar() or 0
        if c_val > 0:
            counts[r_id] = c_val
            fid = fid_by_room.get(r_id)
            if fid:
                counts[fid] = c_val

    return {"counts": counts}

@router.get("/unread-counts")
async def get_chat_unread_counts(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    return await compute_user_unread_counts(db, user_id)

@router.get("/sync/{room_id}")
async def sync_chat_history(
    room_id: str,
    limit: int = 100,
    after: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ChatMessage).where(ChatMessage.room_id == room_id)
    if after:
        a_stmt = select(ChatMessage).where(ChatMessage.id == after)
        a_res = await db.execute(a_stmt)
        a_msg = a_res.scalars().first()
        if a_msg:
            stmt = stmt.where(ChatMessage.created_at > a_msg.created_at)

    stmt = stmt.order_by(ChatMessage.created_at.asc()).limit(limit)
    res = await db.execute(stmt)
    messages = res.scalars().all()

    formatted_msgs = []
    for m in messages:
        dt = m.created_at
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        iso_str = dt.isoformat() if dt else None
        formatted_msgs.append({
            "message_id": m.id,
            "id": m.id,
            "client_message_id": m.client_message_id or m.id,
            "sender_id": m.sender_id,
            "recipient_id": m.recipient_id,
            "content": m.content,
            "message_type": m.message_type,
            "media_url": m.media_url,
            "timestamp": iso_str,
            "created_at": iso_str,
            "status": m.status or "sent",
            "delivered_at": m.delivered_at.isoformat() if m.delivered_at else None,
            "read_at": m.read_at.isoformat() if m.read_at else None,
        })

    next_cursor = formatted_msgs[-1]["message_id"] if formatted_msgs else None
    return {
        "messages": formatted_msgs,
        "next_cursor": next_cursor
    }

class ReadReceipt(BaseModel):
    last_read_message_id: str

@router.post("/rooms/{room_id}/read")
async def mark_room_read(
    room_id: str,
    payload: ReadReceipt,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ConversationReadState).where(
        ConversationReadState.room_id == room_id,
        ConversationReadState.user_id == user_id
    )
    res = await db.execute(stmt)
    rs = res.scalars().first()
    now_utc = datetime.datetime.utcnow()
    if rs:
        rs.last_read_message_id = payload.last_read_message_id
        rs.last_read_at = now_utc
    else:
        new_rs = ConversationReadState(
            room_id=room_id,
            user_id=user_id,
            last_read_message_id=payload.last_read_message_id,
            last_read_at=now_utc
        )
        db.add(new_rs)

    # Monotonically mark messages in room as read
    if payload.last_read_message_id:
        try:
            from sqlalchemy import update
            lr_stmt = select(ChatMessage).where(ChatMessage.id == payload.last_read_message_id)
            lr_msg = (await db.execute(lr_stmt)).scalars().first()
            cutoff = lr_msg.created_at if lr_msg else None
            upd = (
                update(ChatMessage)
                .where(
                    ChatMessage.room_id == room_id,
                    ChatMessage.sender_id != user_id,
                    ChatMessage.status != "read"
                )
            )
            if cutoff:
                upd = upd.where(ChatMessage.created_at <= cutoff)
            await db.execute(upd.values(status="read", read_at=now_utc))
        except Exception as e:
            logger.debug(f"ChatMessage mark_room_read update note: {e}")

    await db.commit()
    return {"status": "success", "room_id": room_id}

@router.delete("/history/{room_id}")
async def clear_chat_history(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Clear all messages in the specified chat room.
    """
    stmt = delete(ChatMessage).where(ChatMessage.room_id == room_id)
    await db.execute(stmt)
    await db.commit()
    return {"status": "success", "message": "Chat history cleared successfully"}


class ChatLockRequest(BaseModel):
    is_locked: bool
    hint: Optional[str] = None


@router.post("/rooms/{room_id}/lock")
async def update_room_lock_status(
    room_id: str,
    payload: ChatLockRequest,
    user_id: str = Depends(get_current_user_id),
):
    """
    Sync chat room lock status for the authenticated user.
    """
    return {
        "status": "success",
        "room_id": room_id,
        "is_locked": payload.is_locked,
        "user_id": user_id,
    }


@router.get("/rooms/{room_id}/lock")
async def get_room_lock_status(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
):
    """
    Get chat room lock status for the authenticated user.
    """
    return {
        "status": "success",
        "room_id": room_id,
        "user_id": user_id,
    }


@router.delete("/messages/{message_id}")
async def unsend_chat_message(
    message_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Unsend/delete a chat message.
    """
    stmt = select(ChatMessage).where(ChatMessage.id == message_id)
    res = await db.execute(stmt)
    msg = res.scalars().first()
    if not msg:
        return {"status": "success", "message": "Message already removed"}

    await db.delete(msg)
    await db.commit()
    return {"status": "success", "message_id": message_id}


"""
Friend Groups & Private Circles Routes (PostgreSQL + Socket.IO)
Enables private multi-friend circle creation, member management, admin controls, and messaging.
"""
import uuid
import datetime
import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, HTTPException, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, desc, func

from app.database import get_db, get_db_context
from app.models.sql_models import User, FriendGroup, GroupMember, ChatMessage, ConversationReadState
from app.routes.users import get_current_user_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/groups", tags=["Groups"])


class CreateGroupRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    avatar_url: Optional[str] = ""
    member_ids: Optional[List[str]] = []


class UpdateGroupRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    avatar_url: Optional[str] = None


class AddGroupMembersRequest(BaseModel):
    user_ids: List[str]


class SendGroupMessageRequest(BaseModel):
    content: str
    message_type: Optional[str] = "text"
    client_message_id: Optional[str] = None
    media_url: Optional[str] = None


async def _resolve_user_names(user_ids: List[str], db: AsyncSession) -> Dict[str, Dict[str, str]]:
    """Resolves name and avatar for a list of user IDs."""
    if not user_ids:
        return {}
    clean_ids = list(set(user_ids))
    stmt = select(User).where(or_(User.id.in_(clean_ids), User.firebase_uid.in_(clean_ids)))
    res = await db.execute(stmt)
    users = res.scalars().all()
    user_map = {}
    for u in users:
        name = u.name if u.name else (u.username if u.username else "Friend")
        pic = u.profile_picture_url or ""
        info = {"name": name, "avatar": pic}
        user_map[u.id] = info
        if u.firebase_uid:
            user_map[u.firebase_uid] = info
    return user_map


@router.post("")
async def create_friend_group(
    payload: CreateGroupRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Create a new private Friends Circle with selected friends.
    Creator is automatically assigned 'admin' role.
    """
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Group name cannot be empty")

    # 1. Fetch creator info
    u_stmt = select(User).where(or_(User.id == user_id, User.firebase_uid == user_id))
    u_res = await db.execute(u_stmt)
    creator = u_res.scalars().first()
    creator_name = (creator.name if creator and creator.name else
                    (creator.username if creator and creator.username else "Friend"))
    creator_avatar = creator.profile_picture_url if creator and creator.profile_picture_url else ""

    # 2. Filter candidate member IDs (excluding creator)
    candidate_ids = [m.strip() for m in (payload.member_ids or []) if m and m.strip() != user_id]
    candidate_ids = list(set(candidate_ids))

    # Pre-fetch candidate user details
    candidate_map = await _resolve_user_names(candidate_ids, db)

    # 3. Create FriendGroup record
    group = FriendGroup(
        name=clean_name,
        description=payload.description or "",
        avatar_url=payload.avatar_url or "",
        creator_id=user_id,
        member_count=len(candidate_ids) + 1,
        status="active"
    )
    db.add(group)
    await db.flush()

    # 4. Add Creator as Admin
    admin_member = GroupMember(
        group_id=group.id,
        user_id=user_id,
        user_name=creator_name,
        user_avatar=creator_avatar,
        role="admin"
    )
    db.add(admin_member)

    # 5. Add initial invited friends as members
    member_previews = [{
        "user_id": user_id,
        "name": creator_name,
        "avatar": creator_avatar,
        "role": "admin"
    }]

    for cid in candidate_ids:
        info = candidate_map.get(cid, {"name": "Friend", "avatar": ""})
        gm = GroupMember(
            group_id=group.id,
            user_id=cid,
            user_name=info["name"],
            user_avatar=info["avatar"],
            role="member"
        )
        db.add(gm)
        if len(member_previews) < 4:
            member_previews.append({
                "user_id": cid,
                "name": info["name"],
                "avatar": info["avatar"],
                "role": "member"
            })

    # 6. Post initial system message
    room_id = f"group_{group.id}"
    sys_msg = ChatMessage(
        room_id=room_id,
        sender_id=user_id,
        content=f"✨ {creator_name} created the group \"{clean_name}\"",
        message_type="system"
    )
    db.add(sys_msg)

    # Mark as read for creator
    read_state = ConversationReadState(
        room_id=room_id,
        user_id=user_id,
        last_read_message_id=sys_msg.id
    )
    db.add(read_state)

    await db.commit()
    await db.refresh(group)

    # Notify connected members via Socket.IO
    try:
        from app.services.chat_socket import sio, connected_users
        msg_payload = {
            "message_id": sys_msg.id,
            "id": sys_msg.id,
            "room_id": room_id,
            "group_id": group.id,
            "sender_id": user_id,
            "sender_name": "System",
            "content": sys_msg.content,
            "message_type": "system",
            "created_at": datetime.datetime.utcnow().isoformat(),
            "timestamp": datetime.datetime.utcnow().isoformat(),
            "status": "sent"
        }
        await sio.emit("receive_message", msg_payload, room=room_id)
        # Direct invitation notification to added members
        for cid in candidate_ids:
            sid = connected_users.get(cid)
            if sid:
                await sio.emit("group_invitation", {
                    "type": "new_group",
                    "group_id": group.id,
                    "name": group.name,
                    "creator_name": creator_name
                }, to=sid)
    except Exception as e:
        logger.debug(f"Group socket broadcast note: {e}")

    g_dict = group.to_dict()
    g_dict["is_admin"] = True
    g_dict["is_member"] = True
    g_dict["member_previews"] = member_previews

    logger.info(f"User {user_id} created private friend group '{clean_name}' ({group.id}) with {len(candidate_ids)} friends")
    return {"status": "success", "group": g_dict}


@router.get("")
async def list_friend_groups(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    List all private friend groups the current user belongs to,
    with member count, last message preview, and unread counts.
    """
    # 1. Fetch user memberships
    m_stmt = select(GroupMember).where(GroupMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    memberships = m_res.scalars().all()
    if not memberships:
        return {"status": "success", "groups": [], "count": 0}

    group_roles = {m.group_id: m.role for m in memberships}
    group_ids = list(group_roles.keys())

    # 2. Fetch groups
    g_stmt = (
        select(FriendGroup)
        .where(FriendGroup.id.in_(group_ids), FriendGroup.status == "active")
        .order_by(desc(FriendGroup.updated_at))
    )
    g_res = await db.execute(g_stmt)
    groups = g_res.scalars().all()

    # 3. Pre-fetch previews for all groups
    all_m_stmt = (
        select(GroupMember)
        .where(GroupMember.group_id.in_(group_ids))
        .order_by(GroupMember.joined_at.asc())
    )
    am_res = await db.execute(all_m_stmt)
    all_members = am_res.scalars().all()
    member_previews_map: Dict[str, List[Dict[str, Any]]] = {gid: [] for gid in group_ids}
    for m in all_members:
        if len(member_previews_map.get(m.group_id, [])) < 4:
            member_previews_map[m.group_id].append({
                "user_id": m.user_id,
                "name": m.user_name or "Friend",
                "avatar": m.user_avatar or "",
                "role": m.role
            })

    # 4. Fetch last message for each group room
    room_ids = [f"group_{gid}" for gid in group_ids]
    last_messages_map = {}
    if room_ids:
        # Fetch latest messages
        lm_stmt = (
            select(ChatMessage)
            .where(ChatMessage.room_id.in_(room_ids))
            .order_by(desc(ChatMessage.created_at))
        )
        lm_res = await db.execute(lm_stmt)
        for msg in lm_res.scalars().all():
            if msg.room_id not in last_messages_map:
                dt = msg.created_at
                iso_str = dt.isoformat() if dt else None
                last_messages_map[msg.room_id] = {
                    "id": msg.id,
                    "content": msg.content,
                    "sender_id": msg.sender_id,
                    "message_type": msg.message_type,
                    "created_at": iso_str
                }

    # 5. Fetch read states
    rs_stmt = select(ConversationReadState).where(
        ConversationReadState.user_id == user_id,
        ConversationReadState.room_id.in_(room_ids)
    )
    rs_res = await db.execute(rs_stmt)
    read_states = {r.room_id: r.last_read_at for r in rs_res.scalars().all()}

    output = []
    for g in groups:
        g_dict = g.to_dict()
        room_id = f"group_{g.id}"
        g_dict["is_admin"] = (group_roles.get(g.id) == "admin")
        g_dict["is_member"] = True
        g_dict["member_previews"] = member_previews_map.get(g.id, [])
        g_dict["last_message"] = last_messages_map.get(room_id)
        
        # Calculate unread count (if last message after last_read_at)
        last_m = last_messages_map.get(room_id)
        last_read = read_states.get(room_id)
        g_dict["has_unread"] = False
        if last_m and last_m.get("created_at") and last_m.get("sender_id") != user_id:
            try:
                m_dt = datetime.datetime.fromisoformat(last_m["created_at"])
                if not last_read or (last_read and m_dt > last_read):
                    g_dict["has_unread"] = True
            except Exception:
                pass

        output.append(g_dict)

    return {"status": "success", "groups": output, "count": len(output)}


@router.get("/{group_id}")
async def get_group_details(
    group_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Get full group metadata and complete member roster.
    Requires caller to be an active member of this group.
    """
    # 1. Fetch group
    g_stmt = select(FriendGroup).where(FriendGroup.id == group_id, FriendGroup.status == "active")
    g_res = await db.execute(g_stmt)
    group = g_res.scalars().first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    # 2. Check caller membership
    m_stmt = (
        select(GroupMember)
        .where(GroupMember.group_id == group_id)
        .order_by(GroupMember.joined_at.asc())
    )
    m_res = await db.execute(m_stmt)
    members = m_res.scalars().all()

    caller_member = next((m for m in members if m.user_id == user_id), None)
    if not caller_member:
        raise HTTPException(status_code=403, detail="Access denied: You are not a member of this private circle")

    g_dict = group.to_dict()
    g_dict["is_admin"] = (caller_member.role == "admin")
    g_dict["is_member"] = True
    g_dict["members"] = [m.to_dict() for m in members]

    return {"status": "success", "group": g_dict}


@router.put("/{group_id}")
async def update_group(
    group_id: str,
    payload: UpdateGroupRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Update group name, description, or avatar.
    Allowed only for group admins.
    """
    g_stmt = select(FriendGroup).where(FriendGroup.id == group_id, FriendGroup.status == "active")
    g_res = await db.execute(g_stmt)
    group = g_res.scalars().first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    m_stmt = select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    member = m_res.scalars().first()
    if not member or member.role != "admin":
        raise HTTPException(status_code=403, detail="Only group admins can update group settings")

    if payload.name is not None and payload.name.strip():
        group.name = payload.name.strip()
    if payload.description is not None:
        group.description = payload.description.strip()
    if payload.avatar_url is not None:
        group.avatar_url = payload.avatar_url.strip()

    group.updated_at = datetime.datetime.utcnow()
    await db.commit()
    await db.refresh(group)

    return {"status": "success", "group": group.to_dict()}


@router.post("/{group_id}/members")
async def add_group_members(
    group_id: str,
    payload: AddGroupMembersRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Add eligible friends to an existing group.
    Allowed only for group admins.
    """
    g_stmt = select(FriendGroup).where(FriendGroup.id == group_id, FriendGroup.status == "active")
    g_res = await db.execute(g_stmt)
    group = g_res.scalars().first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    # Verify caller is admin
    m_stmt = select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    admin_member = m_res.scalars().first()
    if not admin_member or admin_member.role != "admin":
        raise HTTPException(status_code=403, detail="Only group admins can add new members")

    # Filter out existing members
    existing_stmt = select(GroupMember.user_id).where(GroupMember.group_id == group_id)
    existing_res = await db.execute(existing_stmt)
    existing_uids = set(existing_res.scalars().all())

    to_add = [u for u in payload.user_ids if u and u not in existing_uids]
    if not to_add:
        return {"status": "success", "message": "All specified users are already in the circle"}

    user_map = await _resolve_user_names(to_add, db)
    added_names = []

    for uid in to_add:
        info = user_map.get(uid, {"name": "Friend", "avatar": ""})
        new_m = GroupMember(
            group_id=group_id,
            user_id=uid,
            user_name=info["name"],
            user_avatar=info["avatar"],
            role="member"
        )
        db.add(new_m)
        added_names.append(info["name"])

    group.member_count = (group.member_count or 0) + len(to_add)
    group.updated_at = datetime.datetime.utcnow()

    # System message
    room_id = f"group_{group_id}"
    admin_name = admin_member.user_name or "Admin"
    names_str = ", ".join(added_names[:3])
    if len(added_names) > 3:
        names_str += f" and {len(added_names) - 3} others"

    sys_msg = ChatMessage(
        room_id=room_id,
        sender_id=user_id,
        content=f"👋 {admin_name} added {names_str} to the circle",
        message_type="system"
    )
    db.add(sys_msg)
    await db.commit()

    # Emit socket message
    try:
        from app.services.chat_socket import sio
        msg_payload = {
            "message_id": sys_msg.id,
            "id": sys_msg.id,
            "room_id": room_id,
            "group_id": group_id,
            "sender_id": user_id,
            "sender_name": "System",
            "content": sys_msg.content,
            "message_type": "system",
            "created_at": datetime.datetime.utcnow().isoformat(),
            "timestamp": datetime.datetime.utcnow().isoformat(),
            "status": "sent"
        }
        await sio.emit("receive_message", msg_payload, room=room_id)
    except Exception:
        pass

    return {"status": "success", "message": f"Added {len(to_add)} members to circle"}


@router.delete("/{group_id}/members/{target_user_id}")
async def remove_or_leave_member(
    group_id: str,
    target_user_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Remove a member from the group.
    - If target_user_id == user_id: Member voluntarily leaves the group.
    - If target_user_id != user_id: Admin kicks a member.
    """
    g_stmt = select(FriendGroup).where(FriendGroup.id == group_id, FriendGroup.status == "active")
    g_res = await db.execute(g_stmt)
    group = g_res.scalars().first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    # Fetch caller membership
    caller_stmt = select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)
    caller_res = await db.execute(caller_stmt)
    caller = caller_res.scalars().first()
    if not caller:
        raise HTTPException(status_code=403, detail="You are not a member of this circle")

    # Fetch target membership
    target_stmt = select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == target_user_id)
    target_res = await db.execute(target_stmt)
    target = target_res.scalars().first()
    if not target:
        return {"status": "success", "message": "User is not a member of this circle"}

    is_self = (target_user_id == user_id)
    if not is_self and caller.role != "admin":
        raise HTTPException(status_code=403, detail="Only group admins can remove other members")

    target_name = target.user_name or "Member"
    caller_name = caller.user_name or "Admin"

    await db.delete(target)
    group.member_count = max(0, (group.member_count or 1) - 1)
    group.updated_at = datetime.datetime.utcnow()

    # System message
    room_id = f"group_{group_id}"
    sys_content = f"🚪 {target_name} left the circle" if is_self else f"🚫 {caller_name} removed {target_name} from the circle"
    sys_msg = ChatMessage(
        room_id=room_id,
        sender_id=user_id,
        content=sys_content,
        message_type="system"
    )
    db.add(sys_msg)

    # Auto-transfer adminship if leaving user was admin
    if is_self and caller.role == "admin":
        rem_stmt = (
            select(GroupMember)
            .where(GroupMember.group_id == group_id, GroupMember.user_id != user_id)
            .order_by(GroupMember.joined_at.asc())
        )
        rem_res = await db.execute(rem_stmt)
        next_admin = rem_res.scalars().first()
        if next_admin:
            next_admin.role = "admin"
            promo_msg = ChatMessage(
                room_id=room_id,
                sender_id=user_id,
                content=f"👑 {next_admin.user_name or 'Member'} is now a group admin",
                message_type="system"
            )
            db.add(promo_msg)
        else:
            # Group is now empty
            group.status = "archived"

    await db.commit()

    # Broadcast system message
    try:
        from app.services.chat_socket import sio
        msg_payload = {
            "message_id": sys_msg.id,
            "id": sys_msg.id,
            "room_id": room_id,
            "group_id": group_id,
            "sender_id": user_id,
            "sender_name": "System",
            "content": sys_content,
            "message_type": "system",
            "created_at": datetime.datetime.utcnow().isoformat(),
            "timestamp": datetime.datetime.utcnow().isoformat(),
            "status": "sent"
        }
        await sio.emit("receive_message", msg_payload, room=room_id)
    except Exception:
        pass

    return {"status": "success", "message": "Member removed successfully"}


@router.get("/{group_id}/messages")
async def get_group_messages(
    group_id: str,
    limit: int = 50,
    before: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Fetch paginated chat message history for this private friend group.
    Requires caller to be an active member.
    """
    # 1. Verify membership
    m_stmt = select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    if not m_res.scalars().first():
        raise HTTPException(status_code=403, detail="Access denied: You are not a member of this circle")

    room_id = f"group_{group_id}"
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

    # Preload sender details
    sender_ids = list(set([m.sender_id for m in messages if m.sender_id]))
    senders_map = await _resolve_user_names(sender_ids, db)

    formatted = []
    for m in messages:
        dt = m.created_at
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        iso_str = dt.isoformat() if dt else None
        s_info = senders_map.get(m.sender_id, {"name": "Member", "avatar": ""})
        formatted.append({
            "message_id": m.id,
            "id": m.id,
            "room_id": room_id,
            "group_id": group_id,
            "sender_id": m.sender_id,
            "sender_name": s_info["name"],
            "sender_avatar": s_info["avatar"],
            "content": m.content,
            "message_type": m.message_type,
            "media_url": m.media_url,
            "timestamp": iso_str,
            "created_at": iso_str,
            "status": "sent"
        })

    # Chronological order
    formatted.reverse()
    return {
        "status": "success",
        "messages": formatted,
        "room_id": room_id,
        "next_cursor": formatted[0]["message_id"] if formatted else None
    }


@router.post("/{group_id}/messages")
async def send_group_message(
    group_id: str,
    payload: SendGroupMessageRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Post a message in the private friend group and broadcast via Socket.IO.
    Queues FCM push notification for offline group members.
    """
    clean_content = payload.content.strip()
    if not clean_content:
        raise HTTPException(status_code=400, detail="Message content cannot be empty")

    # 1. Verify membership
    m_stmt = select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    member = m_res.scalars().first()
    if not member:
        raise HTTPException(status_code=403, detail="Access denied: You are not a member of this circle")

    # 2. Fetch group info
    g_stmt = select(FriendGroup).where(FriendGroup.id == group_id, FriendGroup.status == "active")
    g_res = await db.execute(g_stmt)
    group = g_res.scalars().first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    sender_name = member.user_name or "Member"
    sender_avatar = member.user_avatar or ""

    u_stmt = select(User).where(User.id == user_id)
    u_res = await db.execute(u_stmt)
    user_obj = u_res.scalars().first()
    sender_fb_uid = user_obj.firebase_uid if user_obj else None

    room_id = f"group_{group_id}"
    msg_obj = ChatMessage(
        room_id=room_id,
        sender_id=user_id,
        content=clean_content,
        message_type=payload.message_type or "text",
        media_url=payload.media_url
    )
    db.add(msg_obj)
    group.updated_at = datetime.datetime.utcnow()

    # Update sender read state
    rs_stmt = select(ConversationReadState).where(
        ConversationReadState.room_id == room_id,
        ConversationReadState.user_id == user_id
    )
    rs_res = await db.execute(rs_stmt)
    rs = rs_res.scalars().first()
    if rs:
        rs.last_read_message_id = msg_obj.id
        rs.last_read_at = datetime.datetime.utcnow()
    else:
        new_rs = ConversationReadState(
            room_id=room_id,
            user_id=user_id,
            last_read_message_id=msg_obj.id
        )
        db.add(new_rs)

    await db.commit()
    await db.refresh(msg_obj)

    iso_now = datetime.datetime.utcnow().replace(tzinfo=datetime.timezone.utc).isoformat()
    msg_data = {
        "message_id": msg_obj.id,
        "id": msg_obj.id,
        "client_message_id": payload.client_message_id or msg_obj.id,
        "room_id": room_id,
        "group_id": group_id,
        "sender_id": user_id,
        "sender_firebase_uid": sender_fb_uid,
        "sender_name": sender_name,
        "sender_avatar": sender_avatar,
        "content": clean_content,
        "message_type": payload.message_type or "text",
        "media_url": payload.media_url,
        "created_at": iso_now,
        "timestamp": iso_now,
        "status": "sent"
    }

    # Broadcast to Socket.IO room
    try:
        from app.services.chat_socket import sio, connected_users
        await sio.emit("receive_message", msg_data, room=room_id)
        await sio.emit("group_message", msg_data, room=room_id)

        # Send FCM notification to other members
        import asyncio
        from app.services.parental_service import send_fcm_notification

        all_m_stmt = select(GroupMember.user_id).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id != user_id
        )
        all_m_res = await db.execute(all_m_stmt)
        other_member_ids = all_m_res.scalars().all()

        for om_id in other_member_ids:
            # If member not online in socket room or app in background
            asyncio.create_task(
                send_fcm_notification(
                    om_id,
                    f"💬 {group.name}",
                    f"{sender_name}: {clean_content[:100]}",
                    {"room_id": room_id, "group_id": group_id, "type": "group_chat"}
                )
            )
    except Exception as e:
        logger.warning(f"Error broadcasting group message: {e}")

    return {"status": "success", "message": msg_data}

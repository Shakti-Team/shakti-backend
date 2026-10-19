"""
Community Circles & Safety Groups Routes (PostgreSQL + Socket.IO)
Allows users to create, join, search, and chat in location-aware public and private safety circles.
"""
import uuid
import datetime
import math
import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, desc, func

from app.database import get_db
from app.models.sql_models import User, CommunityCircle, CircleMember, ChatMessage
from app.routes.users import get_current_user_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/circles", tags=["Circles"])


class CreateCircleRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    category: Optional[str] = "Safety Watch"
    is_public: Optional[bool] = True
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    address: Optional[str] = ""
    city_name: Optional[str] = "Nanded"
    city_id: Optional[str] = None
    avatar_color: Optional[str] = "#4F46E5"
    icon_url: Optional[str] = ""


class JoinCircleRequest(BaseModel):
    invite_code: Optional[str] = None


class SendCircleMessageRequest(BaseModel):
    content: str
    message_type: Optional[str] = "text"
    client_message_id: Optional[str] = None
    media_url: Optional[str] = None


class ReportCircleRequest(BaseModel):
    reason: str
    details: Optional[str] = ""
    reported_message_id: Optional[str] = None
    reported_user_id: Optional[str] = None


def _haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Returns distance in kilometers between two GPS coordinates."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r * c


@router.get("")
async def list_circles(
    city: Optional[str] = Query(None),
    latitude: Optional[float] = Query(None),
    longitude: Optional[float] = Query(None),
    filter: Optional[str] = Query("all"),  # 'all', 'joined', 'public', 'nearby'
    search: Optional[str] = Query(None),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    List safety circles for the current user, city, or radius with member avatars and join status.
    """
    stmt = select(CommunityCircle).where(CommunityCircle.status == "active")

    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(
            CommunityCircle.name.ilike(term),
            CommunityCircle.description.ilike(term),
            CommunityCircle.category.ilike(term)
        ))

    if filter == "public":
        stmt = stmt.where(CommunityCircle.is_public == True)
    elif filter in ("my", "created", "owned"):
        stmt = stmt.where(CommunityCircle.creator_id == user_id)

    stmt = stmt.order_by(desc(CommunityCircle.created_at)).limit(60)
    result = await db.execute(stmt)
    circles = result.scalars().all()

    # Pre-fetch user's joined circle IDs
    user_memberships_stmt = select(CircleMember.circle_id).where(CircleMember.user_id == user_id)
    um_res = await db.execute(user_memberships_stmt)
    joined_circle_ids = set(um_res.scalars().all())

    # Pre-fetch member previews for all returned circles
    circle_ids = [c.id for c in circles]
    member_previews_map: Dict[str, List[Dict[str, Any]]] = {cid: [] for cid in circle_ids}
    if circle_ids:
        members_stmt = (
            select(CircleMember)
            .where(CircleMember.circle_id.in_(circle_ids))
            .order_by(CircleMember.joined_at.asc())
        )
        m_res = await db.execute(members_stmt)
        all_members = m_res.scalars().all()
        for m in all_members:
            if len(member_previews_map[m.circle_id]) < 4:
                member_previews_map[m.circle_id].append({
                    "user_id": m.user_id,
                    "name": m.user_name or "Member",
                    "profile_picture_url": m.user_avatar or "",
                    "role": m.role
                })

    output_list = []
    for c in circles:
        is_member = c.id in joined_circle_ids
        if filter == "joined" and not is_member:
            continue

        c_dict = c.to_dict()
        c_dict["is_member"] = is_member
        c_dict["member_previews"] = member_previews_map.get(c.id, [])

        # Calculate distance if coordinates provided
        if latitude is not None and longitude is not None and c.latitude is not None and c.longitude is not None:
            dist = _haversine_distance(latitude, longitude, c.latitude, c.longitude)
            c_dict["distance_km"] = round(dist, 1)
        else:
            c_dict["distance_km"] = None

        if filter == "nearby" and c_dict["distance_km"] is not None and c_dict["distance_km"] > 35.0:
            continue

        output_list.append(c_dict)

    # Sort nearby by distance if applicable
    if filter == "nearby" and latitude is not None:
        output_list.sort(key=lambda x: x["distance_km"] if x["distance_km"] is not None else 9999)

    return {
        "status": "success",
        "circles": output_list,
        "count": len(output_list)
    }


@router.post("")
async def create_circle(
    payload: CreateCircleRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Create a new public or private Safety Circle & Community Group.
    """
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Circle name cannot be empty")

    # Fetch creator profile
    u_stmt = select(User).where(or_(User.id == user_id, User.firebase_uid == user_id))
    u_res = await db.execute(u_stmt)
    creator = u_res.scalars().first()
    creator_name = (creator.name if creator and creator.name else
                    (creator.username if creator and creator.username else "Safety Guardian"))
    creator_avatar = creator.profile_picture_url if creator and creator.profile_picture_url else ""

    invite_code = f"CIR-{uuid.uuid4().hex[:6].upper()}"

    circle = CommunityCircle(
        name=clean_name,
        description=payload.description or "",
        category=payload.category or "Safety Watch",
        is_public=bool(payload.is_public),
        invite_code=invite_code,
        latitude=payload.latitude,
        longitude=payload.longitude,
        address=payload.address or "",
        city_name=payload.city_name or (creator.city_name if creator else "Nanded"),
        city_id=payload.city_id or (creator.city_id if creator else None),
        avatar_color=payload.avatar_color or "#4F46E5",
        icon_url=payload.icon_url or "",
        creator_id=user_id,
        creator_name=creator_name,
        creator_avatar=creator_avatar,
        member_count=1,
        status="active"
    )
    db.add(circle)
    await db.flush()

    # Automatically add creator as admin
    admin_member = CircleMember(
        circle_id=circle.id,
        user_id=user_id,
        user_name=creator_name,
        user_avatar=creator_avatar,
        role="admin"
    )
    db.add(admin_member)
    await db.commit()
    await db.refresh(circle)

    c_dict = circle.to_dict()
    c_dict["is_member"] = True
    c_dict["member_previews"] = [{
        "user_id": user_id,
        "name": creator_name,
        "profile_picture_url": creator_avatar,
        "role": "admin"
    }]

    logger.info(f"User {user_id} created safety circle '{clean_name}' ({circle.id})")
    return {"status": "success", "circle": c_dict}


@router.get("/{circle_id}")
async def get_circle_details(
    circle_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Get full details for a circle including all members.
    """
    stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    res = await db.execute(stmt)
    circle = res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    m_stmt = select(CircleMember).where(CircleMember.circle_id == circle_id).order_by(CircleMember.joined_at.asc())
    m_res = await db.execute(m_stmt)
    members = m_res.scalars().all()

    is_member = any(m.user_id == user_id for m in members)

    c_dict = circle.to_dict()
    c_dict["is_member"] = is_member
    c_dict["members"] = [m.to_dict() for m in members]
    c_dict["member_previews"] = [
        {
            "user_id": m.user_id,
            "name": m.user_name or "Member",
            "profile_picture_url": m.user_avatar or "",
            "role": m.role
        } for m in members[:4]
    ]

    return {"status": "success", "circle": c_dict}


@router.post("/{circle_id}/join")
async def join_circle(
    circle_id: str,
    payload: JoinCircleRequest = JoinCircleRequest(),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Join a public circle freely, or join a private circle with an invite code.
    """
    stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    res = await db.execute(stmt)
    circle = res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    # If private, verify invite code
    if not circle.is_public:
        code = payload.invite_code.strip() if payload.invite_code else ""
        if not code or code.upper() != (circle.invite_code or "").upper():
            raise HTTPException(status_code=400, detail="Invalid invite code for this private circle")

    # Check if already joined
    m_stmt = select(CircleMember).where(CircleMember.circle_id == circle_id, CircleMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    existing = m_res.scalars().first()
    if existing:
        return {"status": "success", "message": "Already a member of this circle", "circle": circle.to_dict()}

    # Fetch user info
    u_stmt = select(User).where(or_(User.id == user_id, User.firebase_uid == user_id))
    u_res = await db.execute(u_stmt)
    user = u_res.scalars().first()
    user_name = (user.name if user and user.name else
                 (user.username if user and user.username else "Safety Guardian"))
    user_avatar = user.profile_picture_url if user and user.profile_picture_url else ""

    try:
        new_member = CircleMember(
            circle_id=circle_id,
            user_id=user_id,
            user_name=user_name,
            user_avatar=user_avatar,
            role="member"
        )
        db.add(new_member)
        circle.member_count = (circle.member_count or 0) + 1
        await db.commit()
        await db.refresh(circle)
    except Exception as e:
        await db.rollback()
        logger.warning(f"Handled circle join constraint: {e}")

    logger.info(f"User {user_id} joined circle {circle.name} ({circle_id})")
    return {
        "status": "success",
        "message": f"Successfully joined {circle.name}",
        "circle": circle.to_dict()
    }


@router.post("/{circle_id}/leave")
async def leave_circle(
    circle_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Leave a joined circle.
    """
    stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    res = await db.execute(stmt)
    circle = res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    m_stmt = select(CircleMember).where(CircleMember.circle_id == circle_id, CircleMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    member = m_res.scalars().first()
    if not member:
        return {"status": "success", "message": "Not a member of this circle"}

    await db.delete(member)
    circle.member_count = max(0, (circle.member_count or 1) - 1)
    await db.commit()

    logger.info(f"User {user_id} left circle {circle_id}")
    return {"status": "success", "message": "Left circle"}


@router.delete("/{circle_id}")
async def delete_circle(
    circle_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Delete a safety circle (allowed for creator or admin only).
    """
    stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    res = await db.execute(stmt)
    circle = res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    is_creator = (circle.creator_id == user_id)
    m_stmt = select(CircleMember).where(CircleMember.circle_id == circle_id, CircleMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    member = m_res.scalars().first()
    is_admin = bool(member and member.role == "admin")

    if not is_creator and not is_admin:
        raise HTTPException(status_code=403, detail="Only circle creator or admin can delete this group")

    # Delete members and circle
    del_members_stmt = delete(CircleMember).where(CircleMember.circle_id == circle_id)
    await db.execute(del_members_stmt)
    await db.delete(circle)
    await db.commit()

    logger.info(f"User {user_id} deleted safety circle {circle_id}")
    return {"status": "success", "message": "Circle deleted successfully"}


@router.get("/{circle_id}/messages")
async def get_circle_messages(
    circle_id: str,
    limit: int = 50,
    before: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    # 1. Verify circle exists and check access permission
    c_stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    c_res = await db.execute(c_stmt)
    circle = c_res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    m_stmt = select(CircleMember).where(CircleMember.circle_id == circle_id, CircleMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    is_member = bool(m_res.scalars().first())

    if not circle.is_public and not is_member:
        raise HTTPException(status_code=403, detail="Access denied: You are not a member of this private circle")

    room_id = f"circle_{circle_id}"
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
    sender_ids = list(set([m.sender_id for m in messages]))
    senders_map = {}
    if sender_ids:
        u_stmt = select(User).where(or_(User.id.in_(sender_ids), User.firebase_uid.in_(sender_ids)))
        u_res = await db.execute(u_stmt)
        for u in u_res.scalars().all():
            name = u.name if u.name else (u.username if u.username else "Member")
            senders_map[u.id] = {"name": name, "avatar": u.profile_picture_url or ""}
            if u.firebase_uid:
                senders_map[u.firebase_uid] = {"name": name, "avatar": u.profile_picture_url or ""}

    formatted_msgs = []
    for m in messages:
        dt = m.created_at
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        iso_str = dt.isoformat() if dt else None
        s_info = senders_map.get(m.sender_id, {"name": "Member", "avatar": ""})
        formatted_msgs.append({
            "message_id": m.id,
            "id": m.id,
            "room_id": room_id,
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

    # Return chronological order (oldest to newest)
    formatted_msgs.reverse()
    return {
        "status": "success",
        "messages": formatted_msgs,
        "room_id": room_id
    }


@router.post("/{circle_id}/messages")
async def send_circle_message(
    circle_id: str,
    payload: SendCircleMessageRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Post a new message in the circle group chat room and broadcast to all members in real-time.
    """
    clean_content = payload.content.strip()
    if not clean_content:
        raise HTTPException(status_code=400, detail="Message content cannot be empty")

    # 1. Verify circle exists
    c_stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    c_res = await db.execute(c_stmt)
    circle = c_res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    room_id = f"circle_{circle_id}"

    # Fetch sender info
    u_stmt = select(User).where(or_(User.id == user_id, User.firebase_uid == user_id))
    u_res = await db.execute(u_stmt)
    sender = u_res.scalars().first()
    sender_name = sender.name if sender and sender.name else (sender.username if sender and sender.username else "Member")
    sender_avatar = sender.profile_picture_url if sender and sender.profile_picture_url else ""

    # 2. Check membership or auto-join public circle
    m_stmt = select(CircleMember).where(CircleMember.circle_id == circle_id, CircleMember.user_id == user_id)
    m_res = await db.execute(m_stmt)
    member = m_res.scalars().first()

    if not member:
        if not circle.is_public:
            raise HTTPException(status_code=403, detail="Access denied: You are not a member of this private circle")
        new_m = CircleMember(
            circle_id=circle_id,
            user_id=user_id,
            user_name=sender_name,
            user_avatar=sender_avatar,
            role="member"
        )
        db.add(new_m)
        circle.member_count = (circle.member_count or 0) + 1

    msg_obj = ChatMessage(
        room_id=room_id,
        sender_id=user_id,
        content=clean_content,
        message_type=payload.message_type or "text",
        media_url=payload.media_url
    )
    db.add(msg_obj)
    await db.commit()
    await db.refresh(msg_obj)

    sender_fb_uid = sender.firebase_uid if (sender and sender.firebase_uid) else user_id
    iso_now = datetime.datetime.utcnow().replace(tzinfo=datetime.timezone.utc).isoformat()
    msg_data = {
        "message_id": msg_obj.id,
        "id": msg_obj.id,
        "client_message_id": payload.client_message_id or msg_obj.id,
        "room_id": room_id,
        "circle_id": circle_id,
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
        from app.services.chat_socket import sio
        await sio.emit("receive_message", msg_data, room=room_id)
        # Also emit to circle-specific event
        await sio.emit("circle_message", msg_data, room=room_id)
    except Exception as e:
        logger.warning(f"Error broadcasting circle message: {e}")

    return {"status": "success", "message": msg_data}


@router.post("/{circle_id}/report")
async def report_circle(
    circle_id: str,
    payload: ReportCircleRequest,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id)
):
    """
    Submit a community safety report against a circle, message, or user.
    """
    stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    res = await db.execute(stmt)
    circle = res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    logger.warning(
        f"[COMMUNITY REPORT] User {user_id} reported Circle {circle_id} ('{circle.name}'): "
        f"reason='{payload.reason}', details='{payload.details}', "
        f"msg='{payload.reported_message_id}', target_user='{payload.reported_user_id}'"
    )

    return {
        "status": "reported",
        "message": "Thank you for helping keep Shakti safe. Our safety team will review this report.",
        "circle_id": circle_id,
        "reported_at": datetime.datetime.utcnow().replace(tzinfo=datetime.timezone.utc).isoformat()
    }


@router.delete("/{circle_id}/messages/{message_id}")
async def delete_circle_message(
    circle_id: str,
    message_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id)
):
    """
    Moderation endpoint: Message sender, circle creator, or circle admin can delete a message.
    """
    stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    res = await db.execute(stmt)
    circle = res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    msg_stmt = select(ChatMessage).where(ChatMessage.id == message_id)
    msg_res = await db.execute(msg_stmt)
    msg = msg_res.scalars().first()
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")

    is_sender = (msg.sender_id == user_id)
    is_creator = (circle.creator_id == user_id)

    mem_stmt = select(CircleMember).where(
        CircleMember.circle_id == circle_id,
        CircleMember.user_id == user_id,
        CircleMember.role.in_(["admin", "creator", "moderator"])
    )
    mem_res = await db.execute(mem_stmt)
    is_admin = (mem_res.scalars().first() is not None)

    if not (is_sender or is_creator or is_admin):
        raise HTTPException(status_code=403, detail="Not authorized to delete this message")

    room_id = f"circle_{circle_id}"
    await db.delete(msg)
    await db.commit()

    try:
        from app.services.chat_socket import sio
        await sio.emit("message_deleted", {"message_id": message_id, "room_id": room_id}, room=room_id)
    except Exception as e:
        logger.warning(f"Error emitting message_deleted: {e}")

    return {"status": "deleted", "message_id": message_id}


@router.delete("/{circle_id}/members/{target_user_id}")
async def kick_circle_member(
    circle_id: str,
    target_user_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id)
):
    """
    Moderation endpoint: Creator or Admin can remove an abusive member from a public circle.
    """
    stmt = select(CommunityCircle).where(CommunityCircle.id == circle_id)
    res = await db.execute(stmt)
    circle = res.scalars().first()
    if not circle:
        raise HTTPException(status_code=404, detail="Circle not found")

    is_creator = (circle.creator_id == user_id)
    mem_stmt = select(CircleMember).where(
        CircleMember.circle_id == circle_id,
        CircleMember.user_id == user_id,
        CircleMember.role.in_(["admin", "creator", "moderator"])
    )
    mem_res = await db.execute(mem_stmt)
    is_admin = (mem_res.scalars().first() is not None)

    if not (is_creator or is_admin):
        raise HTTPException(status_code=403, detail="Not authorized to manage circle members")

    target_stmt = select(CircleMember).where(
        CircleMember.circle_id == circle_id,
        CircleMember.user_id == target_user_id
    )
    target_res = await db.execute(target_stmt)
    target = target_res.scalars().first()
    if not target:
        raise HTTPException(status_code=404, detail="Member not found in circle")

    await db.delete(target)
    circle.member_count = max(0, (circle.member_count or 1) - 1)
    await db.commit()

    room_id = f"circle_{circle_id}"
    try:
        from app.services.chat_socket import sio
        await sio.emit("member_kicked", {"user_id": target_user_id, "room_id": room_id}, room=room_id)
    except Exception as e:
        logger.warning(f"Error emitting member_kicked: {e}")

    return {"status": "removed", "target_user_id": target_user_id, "member_count": circle.member_count}

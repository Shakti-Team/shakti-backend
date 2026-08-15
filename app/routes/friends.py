"""
Friends and Connections Routes (PostgreSQL)
Covers: Sending friend/parent requests, accepting requests, listing connections, and real-time alerts.
"""
import datetime
import random
import string
import base64
import json
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, desc

from app.database import get_db, get_db_context
from app.models.sql_models import User, Connection, ConnectionRequest, Guardian, ChatMessage
from app.services.realtime_service import realtime_service

router = APIRouter(prefix="/api/friends", tags=["Friends"])

class FriendRequest(BaseModel):
    target_user_id: str
    connection_type: str = "friend"  # 'friend' or 'parent'

class AcceptRequest(BaseModel):
    request_id: str
    pairing_code: Optional[str] = None

async def get_current_user_id(authorization: Optional[str] = Header(None), x_user_id: Optional[str] = Header(None)) -> str:
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
        try:
            payload_b64 = token.split(".")[1]
            payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
            if "user_id" in payload:
                return payload["user_id"]
            if "uid" in payload:
                return payload["uid"]
        except Exception:
            pass
    if x_user_id:
        return x_user_id
    return "current_user_id"

def generate_pairing_code():
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))


@router.post("/request")
async def send_connection_request(
    req: FriendRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    # Check if a pending request already exists
    stmt = select(ConnectionRequest).where(
        ConnectionRequest.from_user_id == user_id,
        ConnectionRequest.to_user_id == req.target_user_id,
        ConnectionRequest.status == "pending"
    )
    res = await db.execute(stmt)
    if res.scalars().first():
        raise HTTPException(status_code=400, detail="Request already sent")

    pairing_code = generate_pairing_code() if req.connection_type == "parent" else None
    
    conn_req = ConnectionRequest(
        from_user_id=user_id,
        to_user_id=req.target_user_id,
        connection_type=req.connection_type,
        status="pending",
        pairing_code=pairing_code,
    )
    db.add(conn_req)
    await db.commit()

    # Notify target user via WebSocket
    try:
        u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
        u_res = await db.execute(u_stmt)
        current_user = u_res.scalars().first()
        sender_name = current_user.name if current_user and current_user.name else "Someone"
        await realtime_service.send_personal_message(req.target_user_id, {
            "type": "friend_request",
            "title": "New Request",
            "message": f"{sender_name} sent you a {req.connection_type} request."
        })
    except Exception as e:
        print(f"Failed to send WS notification: {e}")

    return {
        "status": "success",
        "message": f"{req.connection_type.capitalize()} request sent",
        "request_id": conn_req.id,
        "pairing_code": pairing_code
    }


@router.post("/accept")
async def accept_connection_request(
    req: AcceptRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ConnectionRequest).where(ConnectionRequest.id == req.request_id)
    res = await db.execute(stmt)
    request = res.scalars().first()
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")

    if request.to_user_id != user_id and user_id != "current_user_id":
        raise HTTPException(status_code=403, detail="Not authorized to accept this request")

    if request.status != "pending":
        raise HTTPException(status_code=400, detail="Request is not pending")

    if request.connection_type == "parent":
        if req.pairing_code and request.pairing_code and request.pairing_code != req.pairing_code:
            raise HTTPException(status_code=400, detail="Invalid pairing code")

    # Update request status
    request.status = "accepted"
    request.updated_at = datetime.datetime.utcnow()

    # Create connection
    conn = Connection(
        user_id_1=request.from_user_id,
        user_id_2=request.to_user_id,
        connection_type=request.connection_type,
    )
    db.add(conn)
    await db.commit()

    # If this is a parent connection, create guardian link
    if request.connection_type == "parent":
        from app.services.parental_service import create_guardian_link
        from_u_stmt = select(User).where(or_(User.firebase_uid == request.from_user_id, User.id == request.from_user_id))
        to_u_stmt = select(User).where(or_(User.firebase_uid == request.to_user_id, User.id == request.to_user_id))
        from_u = (await db.execute(from_u_stmt)).scalars().first()
        to_u = (await db.execute(to_u_stmt)).scalars().first()

        if to_u and to_u.parent_code:
            guardian_id = request.to_user_id
            child_id = request.from_user_id
        elif from_u and from_u.parent_code:
            guardian_id = request.from_user_id
            child_id = request.to_user_id
        else:
            guardian_id = request.to_user_id
            child_id = request.from_user_id

        await create_guardian_link(guardian_id=guardian_id, child_id=child_id)

    # Notify original sender
    try:
        u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
        u_res = await db.execute(u_stmt)
        current_user = u_res.scalars().first()
        acceptor_name = current_user.name if current_user and current_user.name else "Someone"
        await realtime_service.send_personal_message(request.from_user_id, {
            "type": "friend_accept",
            "title": "Request Accepted",
            "message": f"{acceptor_name} accepted your request."
        })
    except Exception as e:
        print(f"Failed to send WS notification: {e}")

    return {"status": "success", "message": "Request accepted"}


@router.post("/reject")
async def reject_connection_request(
    req: AcceptRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ConnectionRequest).where(ConnectionRequest.id == req.request_id)
    res = await db.execute(stmt)
    request = res.scalars().first()
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")

    request.status = "rejected"
    request.updated_at = datetime.datetime.utcnow()
    await db.commit()
    return {"status": "success", "message": "Request rejected"}


@router.get("/list")
async def get_connections(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Connection).where(
        or_(Connection.user_id_1 == user_id, Connection.user_id_2 == user_id)
    )
    res = await db.execute(stmt)
    connections = res.scalars().all()
    result = []

    for c in connections:
        other_id = c.user_id_2 if c.user_id_1 == user_id else c.user_id_1
        u_stmt = select(User).where(or_(User.firebase_uid == other_id, User.id == other_id))
        u_res = await db.execute(u_stmt)
        other_user = u_res.scalars().first()

        pair = sorted([user_id, other_id])
        room_id = f"dm_{pair[0]}_{pair[1]}"
        
        msg_stmt = select(ChatMessage).where(ChatMessage.room_id == room_id).order_by(desc(ChatMessage.created_at)).limit(1)
        msg_res = await db.execute(msg_stmt)
        last_msg = msg_res.scalars().first()

        result.append({
            "connection_id": c.id,
            "user_id": other_id,
            "username": other_user.username if other_user and other_user.username else "Unknown",
            "name": (other_user.name or f"{other_user.first_name} {other_user.last_name}".strip()) if other_user else "Unknown",
            "profile_picture_url": other_user.profile_picture_url if other_user else "",
            "connection_type": c.connection_type,
            "room_id": room_id,
            "last_message": last_msg.content if last_msg else None
        })

    return result


@router.get("/unread-counts")
async def get_friends_unread_counts(user_id: str = Depends(get_current_user_id)):
    return {"counts": {}}


@router.get("/requests")
async def get_incoming_requests(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ConnectionRequest).where(
        ConnectionRequest.to_user_id == user_id,
        ConnectionRequest.status == "pending"
    ).limit(50)
    res = await db.execute(stmt)
    requests = res.scalars().all()
    result = []

    for r in requests:
        u_stmt = select(User).where(or_(User.firebase_uid == r.from_user_id, User.id == r.from_user_id))
        u_res = await db.execute(u_stmt)
        from_user = u_res.scalars().first()

        result.append({
            "request_id": r.id,
            "from_user_id": r.from_user_id,
            "username": from_user.username if from_user and from_user.username else "Unknown",
            "name": (from_user.name or f"{from_user.first_name} {from_user.last_name}".strip()) if from_user else "Unknown",
            "profile_picture_url": from_user.profile_picture_url if from_user else "",
            "connection_type": r.connection_type,
            "created_at": r.created_at.isoformat() if r.created_at else None
        })

    return result


@router.get("/sent-requests")
async def get_sent_requests(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ConnectionRequest).where(
        ConnectionRequest.from_user_id == user_id,
        ConnectionRequest.status == "pending"
    ).limit(50)
    res = await db.execute(stmt)
    requests = res.scalars().all()
    result = []

    for r in requests:
        u_stmt = select(User).where(or_(User.firebase_uid == r.to_user_id, User.id == r.to_user_id))
        u_res = await db.execute(u_stmt)
        to_user = u_res.scalars().first()

        result.append({
            "request_id": r.id,
            "to_user_id": r.to_user_id,
            "username": to_user.username if to_user and to_user.username else "Unknown",
            "name": (to_user.name or f"{to_user.first_name} {to_user.last_name}".strip()) if to_user else "Unknown",
            "profile_picture_url": to_user.profile_picture_url if to_user else "",
            "connection_type": r.connection_type,
            "pairing_code": r.pairing_code,
            "created_at": r.created_at.isoformat() if r.created_at else None
        })

    return result

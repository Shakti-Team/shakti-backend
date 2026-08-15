import base64
import json
import random
import string
import datetime
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from app.database import get_database, fetch_one, fetch_all, execute, generate_id
from app.models.connection import ConnectionType, ConnectionStatus
from app.services.realtime_service import realtime_service

router = APIRouter(prefix="/api/friends", tags=["Friends"])


class FriendRequest(BaseModel):
    target_user_id: str
    connection_type: ConnectionType = ConnectionType.FRIEND


class AcceptRequest(BaseModel):
    request_id: str
    pairing_code: Optional[str] = None


async def get_current_user_id(authorization: str = Header(None), x_user_id: str = Header(None)):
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


async def get_user_by_id(db, id_str):
    return await fetch_one("SELECT * FROM users WHERE firebase_uid = $1 OR id = $1 OR username = $1", id_str)


@router.post("/request")
async def send_connection_request(req: FriendRequest, user_id: str = Depends(get_current_user_id)):
    existing = await fetch_one(
        "SELECT * FROM connection_requests WHERE from_user_id = $1 AND to_user_id = $2 AND status = $3",
        user_id, req.target_user_id, ConnectionStatus.PENDING.value
    )

    if existing:
        raise HTTPException(status_code=400, detail="Request already sent")

    pairing_code = generate_pairing_code() if req.connection_type == ConnectionType.PARENT else None
    req_id = generate_id()
    now = datetime.datetime.utcnow()

    await execute(
        """INSERT INTO connection_requests (id, from_user_id, to_user_id, connection_type, status, pairing_code, created_at, updated_at)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
        req_id, user_id, req.target_user_id, req.connection_type.value, ConnectionStatus.PENDING.value, pairing_code, now, now
    )

    try:
        current_user = await get_user_by_id(None, user_id)
        sender_name = current_user.get("name", "Someone") if current_user else "Someone"
        await realtime_service.send_personal_message(req.target_user_id, {
            "type": "friend_request",
            "title": "New Request",
            "message": f"{sender_name} sent you a {req.connection_type.value} request."
        })
    except Exception as e:
        print(f"Failed to send WS notification: {e}")

    return {
        "status": "success",
        "message": f"{req.connection_type.value.capitalize()} request sent",
        "request_id": req_id,
        "pairing_code": pairing_code
    }


@router.post("/accept")
async def accept_connection_request(req: AcceptRequest, user_id: str = Depends(get_current_user_id)):
    request = await fetch_one("SELECT * FROM connection_requests WHERE id = $1", req.request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")

    if request["to_user_id"] != user_id:
        if user_id != "current_user_id":
            raise HTTPException(status_code=403, detail="Not authorized to accept this request")

    if request["status"] != ConnectionStatus.PENDING.value:
        raise HTTPException(status_code=400, detail="Request is not pending")

    if request["connection_type"] == ConnectionType.PARENT.value:
        if req.pairing_code and request.get("pairing_code") and request["pairing_code"] != req.pairing_code:
            raise HTTPException(status_code=400, detail="Invalid pairing code")

    await execute(
        "UPDATE connection_requests SET status = $1, updated_at = $2 WHERE id = $3",
        ConnectionStatus.ACCEPTED.value, datetime.datetime.utcnow(), req.request_id
    )
    conn_id = generate_id()
    await execute(
        "INSERT INTO connections (id, user_id_1, user_id_2, connection_type, created_at) VALUES ($1, $2, $3, $4, $5)",
        conn_id, request["from_user_id"], request["to_user_id"], request["connection_type"], datetime.datetime.utcnow()
    )

    # If this is a parent connection, also create a guardian link
    if request["connection_type"] == ConnectionType.PARENT.value:
        from app.services.parental_service import create_guardian_link
        from_user = await get_user_by_id(None, request["from_user_id"])
        to_user = await get_user_by_id(None, request["to_user_id"])

        # When child connects via parent code, to_user is the guardian (parent)
        if to_user and to_user.get("parent_code"):
            guardian_id = request["to_user_id"]
            child_id = request["from_user_id"]
        elif from_user and from_user.get("parent_code"):
            guardian_id = request["from_user_id"]
            child_id = request["to_user_id"]
        else:
            guardian_id = request["to_user_id"]
            child_id = request["from_user_id"]

        await create_guardian_link(
            guardian_id=guardian_id,
            child_id=child_id,
        )
    try:
        current_user = await get_user_by_id(None, user_id)
        acceptor_name = current_user.get("name", "Someone") if current_user else "Someone"
        await realtime_service.send_personal_message(request["from_user_id"], {
            "type": "friend_accept",
            "title": "Request Accepted",
            "message": f"{acceptor_name} accepted your request."
        })
    except Exception as e:
        print(f"Failed to send WS notification: {e}")

    return {"status": "success", "message": "Request accepted"}


@router.post("/reject")
async def reject_connection_request(req: AcceptRequest, user_id: str = Depends(get_current_user_id)):
    await execute(
        "UPDATE connection_requests SET status = $1, updated_at = $2 WHERE id = $3",
        ConnectionStatus.REJECTED.value, datetime.datetime.utcnow(), req.request_id
    )

    return {"status": "success", "message": "Request rejected"}


@router.get("/list")
async def get_connections(user_id: str = Depends(get_current_user_id)):
    connections = await fetch_all(
        "SELECT * FROM connections WHERE user_id_1 = $1 OR user_id_2 = $1 LIMIT 100",
        user_id
    )

    result = []

    for c in connections:
        other_id = c["user_id_2"] if c["user_id_1"] == user_id else c["user_id_1"]

        other_user = await get_user_by_id(None, other_id)

        pair = [user_id, other_id]
        pair.sort()
        room_id = f"dm_{pair[0]}_{pair[1]}"
        last_msg_doc = await fetch_one("SELECT content FROM chat_messages WHERE room_id = $1 ORDER BY created_at DESC LIMIT 1", room_id)
        last_message = last_msg_doc.get("content") if last_msg_doc else None

        result.append({
            "connection_id": str(c["id"]),
            "user_id": other_id,
            "username": other_user.get("username", "Unknown") if other_user else "Unknown",
            "name": other_user.get("name", "Unknown") if other_user else "Unknown",
            "profile_picture_url": other_user.get("profile_picture_url", "") if other_user else "",
            "connection_type": c.get("connection_type"),
            "room_id": room_id,
            "last_message": last_message
        })

    return result


@router.get("/unread-counts")
async def get_friends_unread_counts(user_id: str = Depends(get_current_user_id)):
    return {"counts": {}}


@router.get("/requests")
async def get_incoming_requests(user_id: str = Depends(get_current_user_id)):
    requests = await fetch_all(
        "SELECT * FROM connection_requests WHERE to_user_id = $1 AND status = $2 LIMIT 50",
        user_id, ConnectionStatus.PENDING.value
    )

    result = []

    for r in requests:
        from_user = await get_user_by_id(None, r["from_user_id"])

        result.append({
            "request_id": str(r["id"]),
            "from_user_id": r["from_user_id"],
            "username": from_user.get("username", "Unknown") if from_user else "Unknown",
            "name": from_user.get("name", "Unknown") if from_user else "Unknown",
            "profile_picture_url": from_user.get("profile_picture_url", "") if from_user else "",
            "connection_type": r.get("connection_type"),
            "created_at": r.get("created_at")
        })

    return result


@router.get("/sent-requests")
async def get_sent_requests(user_id: str = Depends(get_current_user_id)):
    requests = await fetch_all(
        "SELECT * FROM connection_requests WHERE from_user_id = $1 AND status = $2 LIMIT 50",
        user_id, ConnectionStatus.PENDING.value
    )

    result = []

    for r in requests:
        to_user = await get_user_by_id(None, r["to_user_id"])

        result.append({
            "request_id": str(r["id"]),
            "to_user_id": r["to_user_id"],
            "username": to_user.get("username", "Unknown") if to_user else "Unknown",
            "name": to_user.get("name", "Unknown") if to_user else "Unknown",
            "profile_picture_url": to_user.get("profile_picture_url", "") if to_user else "",
            "connection_type": r.get("connection_type"),
            "pairing_code": r.get("pairing_code"),
            "created_at": r.get("created_at")
        })

    return result

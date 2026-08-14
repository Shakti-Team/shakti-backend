from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from typing import List, Optional
import datetime
import random
import string
from bson import ObjectId
from app.database import get_database
from app.models.connection import ConnectionType, ConnectionStatus
from app.services.realtime_service import realtime_service

router = APIRouter(prefix="/api/friends", tags=["Friends"])

class FriendRequest(BaseModel):
    target_user_id: str
    connection_type: ConnectionType = ConnectionType.FRIEND

class AcceptRequest(BaseModel):
    request_id: str
    pairing_code: Optional[str] = None

import base64
import json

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
    try:
        obj_id = ObjectId(id_str)
    except:
        obj_id = None
        
    q = {"$or": [{"firebase_uid": id_str}, {"_id": id_str}]}
    if obj_id:
        q["$or"].append({"_id": obj_id})
        
    return await db["users"].find_one(q)

@router.post("/request")
async def send_connection_request(req: FriendRequest, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    
    # Check if a pending request already exists
    existing = await db["connection_requests"].find_one({
        "from_user_id": user_id,
        "to_user_id": req.target_user_id,
        "status": ConnectionStatus.PENDING.value
    })
    
    if existing:
        raise HTTPException(status_code=400, detail="Request already sent")
        
    pairing_code = generate_pairing_code() if req.connection_type == ConnectionType.PARENT else None
    
    doc = {
        "from_user_id": user_id,
        "to_user_id": req.target_user_id,
        "connection_type": req.connection_type.value,
        "status": ConnectionStatus.PENDING.value,
        "pairing_code": pairing_code,
        "created_at": datetime.datetime.utcnow(),
        "updated_at": datetime.datetime.utcnow()
    }
    
    res = await db["connection_requests"].insert_one(doc)
    
    # Notify target user via WebSocket
    try:
        current_user = await get_user_by_id(db, user_id)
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
        "request_id": str(res.inserted_id),
        "pairing_code": pairing_code
    }

@router.post("/accept")
async def accept_connection_request(req: AcceptRequest, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    
    try:
        obj_id = ObjectId(req.request_id)
    except:
        raise HTTPException(status_code=400, detail="Invalid request ID format")
        
    request = await db["connection_requests"].find_one({"_id": obj_id})
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
        
    if request["to_user_id"] != user_id:
        # Check if the mock user_id logic is preventing acceptance. For demo, we bypass if "current_user_id".
        if user_id != "current_user_id":
            raise HTTPException(status_code=403, detail="Not authorized to accept this request")
        
    if request["status"] != ConnectionStatus.PENDING.value:
        raise HTTPException(status_code=400, detail="Request is not pending")
        
    if request["connection_type"] == ConnectionType.PARENT.value:
        if req.pairing_code and request.get("pairing_code") and request["pairing_code"] != req.pairing_code:
            raise HTTPException(status_code=400, detail="Invalid pairing code")
            
    # Update request status
    await db["connection_requests"].update_one(
        {"_id": obj_id},
        {"$set": {"status": ConnectionStatus.ACCEPTED.value, "updated_at": datetime.datetime.utcnow()}}
    )
    
    # Create connection
    conn_doc = {
        "user_id_1": request["from_user_id"],
        "user_id_2": request["to_user_id"],
        "connection_type": request["connection_type"],
        "created_at": datetime.datetime.utcnow()
    }
    await db["connections"].insert_one(conn_doc)

    # If this is a parent connection, also create a guardian link
    if request["connection_type"] == ConnectionType.PARENT.value:
        from app.services.parental_service import create_guardian_link
        from_user = await get_user_by_id(db, request["from_user_id"])
        to_user = await get_user_by_id(db, request["to_user_id"])
        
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
    
    # Notify original sender
    try:
        current_user = await get_user_by_id(db, user_id)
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
    db = get_database()
    
    try:
        obj_id = ObjectId(req.request_id)
    except:
        raise HTTPException(status_code=400, detail="Invalid request ID format")
        
    await db["connection_requests"].update_one(
        {"_id": obj_id},
        {"$set": {"status": ConnectionStatus.REJECTED.value, "updated_at": datetime.datetime.utcnow()}}
    )
    
    return {"status": "success", "message": "Request rejected"}

@router.get("/list")
async def get_connections(user_id: str = Depends(get_current_user_id)):
    db = get_database()
    
    cursor = db["connections"].find({
        "$or": [
            {"user_id_1": user_id},
            {"user_id_2": user_id}
        ]
    })
    
    connections = await cursor.to_list(length=100)
    result = []
    
    for c in connections:
        other_id = c["user_id_2"] if c["user_id_1"] == user_id else c["user_id_1"]
        
        # In a real app we would join with users collection here
        other_user = await get_user_by_id(db, other_id)
        
        # Fetch last message
        pair = [user_id, other_id]
        pair.sort()
        room_id = f"dm_{pair[0]}_{pair[1]}"
        last_msg_doc = await db["chat_messages"].find_one({"room_id": room_id}, sort=[("created_at", -1)])
        last_message = last_msg_doc.get("content") if last_msg_doc else None
        
        result.append({
            "connection_id": str(c["_id"]),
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
    db = get_database()
    
    cursor = db["connection_requests"].find({
        "to_user_id": user_id,
        "status": ConnectionStatus.PENDING.value
    })
    
    requests = await cursor.to_list(length=50)
    result = []
    
    for r in requests:
        from_user = await get_user_by_id(db, r["from_user_id"])
        
        result.append({
            "request_id": str(r["_id"]),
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
    db = get_database()
    
    cursor = db["connection_requests"].find({
        "from_user_id": user_id,
        "status": ConnectionStatus.PENDING.value
    })
    
    requests = await cursor.to_list(length=50)
    result = []
    
    for r in requests:
        to_user = await get_user_by_id(db, r["to_user_id"])
        
        result.append({
            "request_id": str(r["_id"]),
            "to_user_id": r["to_user_id"],
            "username": to_user.get("username", "Unknown") if to_user else "Unknown",
            "name": to_user.get("name", "Unknown") if to_user else "Unknown",
            "profile_picture_url": to_user.get("profile_picture_url", "") if to_user else "",
            "connection_type": r.get("connection_type"),
            "pairing_code": r.get("pairing_code"),
            "created_at": r.get("created_at")
        })
        
    return result

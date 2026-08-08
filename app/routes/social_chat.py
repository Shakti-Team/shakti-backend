from fastapi import APIRouter, HTTPException, Depends, Header
from typing import Optional, List
from app.database import get_database
from app.models.social_chat import SocialChatMessage
from datetime import datetime

router = APIRouter(prefix="/api/chat", tags=["SocialChat"])

def get_current_user(authorization: Optional[str] = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization Header")
    token = authorization.replace("Bearer ", "").strip()
    return token

@router.get("/history/{room_id}")
async def get_chat_history(room_id: str, limit: int = 50, offset: int = 0, uid: str = Depends(get_current_user)):
    db = get_database()
    
    # Mark messages from the other user as read
    await db.chat_messages.update_many(
        {"room_id": room_id, "sender_id": {"$ne": uid}, "is_read": False},
        {"$set": {"is_read": True}}
    )

    cursor = db.chat_messages.find({"room_id": room_id}).sort("timestamp", 1).skip(offset).limit(limit)
    
    messages = []
    async for msg in cursor:
        msg["_id"] = str(msg["_id"])
        messages.append(msg)
        
    return {"messages": messages}

@router.get("/unread")
async def get_unread_counts(uid: str = Depends(get_current_user)):
    db = get_database()
    pipeline = [
        {"$match": {"sender_id": {"$ne": uid}, "is_read": False}},
        {"$group": {"_id": "$room_id", "count": {"$sum": 1}}}
    ]
    cursor = db.chat_messages.aggregate(pipeline)
    
    counts = {}
    async for row in cursor:
        counts[row["_id"]] = row["count"]
        
    return counts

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

@router.get("/history/{other_user_id}")
async def get_chat_history(other_user_id: str, limit: int = 50, offset: int = 0, uid: str = Depends(get_current_user)):
    db = get_database()
    cursor = db.chat_messages.find({
        "$or": [
            {"sender_id": uid, "receiver_id": other_user_id},
            {"sender_id": other_user_id, "receiver_id": uid}
        ]
    }).sort("timestamp", -1).skip(offset).limit(limit)
    
    messages = []
    async for msg in cursor:
        msg["_id"] = str(msg["_id"])
        messages.append(msg)
        
    return {"messages": messages}

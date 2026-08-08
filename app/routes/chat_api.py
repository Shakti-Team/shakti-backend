from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from typing import List, Optional
import datetime
from bson import ObjectId
from app.database import get_database
from app.routes.friends import get_current_user_id

router = APIRouter(prefix="/api/chat", tags=["Chat"])

@router.get("/rooms")
@router.get("/conversations")
async def get_chat_rooms(user_id: str = Depends(get_current_user_id)):
    db = get_database()
    # Mocking room data as conversations are already returned by friends/list
    return []

@router.get("/history/{room_id}")
async def get_chat_history(room_id: str, limit: int = 50, before: Optional[str] = None, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    query = {"room_id": room_id}
    if before:
        # Find the message with id == before
        msg = await db["chat_messages"].find_one({"message_id": before})
        if msg:
            query["created_at"] = {"$lt": msg["created_at"]}
            
    cursor = db["chat_messages"].find(query).sort("created_at", -1).limit(limit)
    messages = await cursor.to_list(length=limit)
    
    # Format messages
    formatted_msgs = []
    for m in messages:
        formatted_msgs.append({
            "message_id": m.get("message_id", str(m["_id"])),
            "client_message_id": m.get("client_message_id", ""),
            "sender_id": m.get("sender_id", ""),
            "content": m.get("content", ""),
            "timestamp": m.get("created_at").isoformat() if isinstance(m.get("created_at"), datetime.datetime) else m.get("created_at"),
            "status": "read" if m.get("is_read") else "sent"
        })
    
    next_cursor = formatted_msgs[-1]["message_id"] if formatted_msgs else None
    
    return {
        "messages": formatted_msgs,
        "next_cursor": next_cursor
    }

@router.get("/unread-counts")
async def get_chat_unread_counts(user_id: str = Depends(get_current_user_id)):
    db = get_database()
    pipeline = [
        {"$match": {
            "room_id": {"$regex": user_id},
            "sender_id": {"$ne": user_id},
            "is_read": False
        }},
        {"$group": {
            "_id": "$room_id",
            "count": {"$sum": 1}
        }}
    ]
    cursor = db["chat_messages"].aggregate(pipeline)
    counts = {}
    async for doc in cursor:
        counts[doc["_id"]] = doc["count"]
        
    return {"counts": counts}

@router.get("/sync/{room_id}")
async def sync_chat_history(room_id: str, limit: int = 100, after: Optional[str] = None, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    query = {"room_id": room_id}
    if after:
        msg = await db["chat_messages"].find_one({"message_id": after})
        if msg:
            query["created_at"] = {"$gt": msg["created_at"]}
            
    cursor = db["chat_messages"].find(query).sort("created_at", 1).limit(limit)
    messages = await cursor.to_list(length=limit)
    
    formatted_msgs = []
    for m in messages:
        formatted_msgs.append({
            "message_id": m.get("message_id", str(m["_id"])),
            "client_message_id": m.get("client_message_id", ""),
            "sender_id": m.get("sender_id", ""),
            "content": m.get("content", ""),
            "timestamp": m.get("created_at").isoformat() if isinstance(m.get("created_at"), datetime.datetime) else m.get("created_at"),
            "status": "read" if m.get("is_read") else "sent"
        })
        
    next_cursor = formatted_msgs[-1]["message_id"] if formatted_msgs else None
    
    return {
        "messages": formatted_msgs,
        "next_cursor": next_cursor
    }

class ReadReceipt(BaseModel):
    last_read_message_id: str

@router.post("/rooms/{room_id}/read")
async def mark_room_read(room_id: str, payload: ReadReceipt, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    await db["chat_messages"].update_many(
        {"room_id": room_id, "sender_id": {"$ne": user_id}, "is_read": False},
        {"$set": {"is_read": True}}
    )
    return {"status": "success"}

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import List, Optional
import datetime
from bson import ObjectId
from app.database import get_database

router = APIRouter(prefix="/api/friends", tags=["Friends"])

class FriendRequest(BaseModel):
    target_user_id: str

# Mock Auth Dependency for now (assuming JWT in real life)
def get_current_user_id():
    # In production, extract user_id from token
    # Hardcoding a mock user_id for demo purposes
    return "current_user_id"

@router.get("/search")
async def search_users(query: str):
    db = get_database()
    if not db:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    # In a real app, query `users` collection.
    # We will mock it here for demonstration since we don't have the full user schema.
    return [
        {"user_id": "test_user_1", "username": "kalindi_ranbows", "is_guardian": False},
        {"user_id": "test_user_2", "username": "silvaqueen15", "is_guardian": True}
    ]

@router.post("/request")
async def send_friend_request(req: FriendRequest, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    doc = {
        "from_user_id": user_id,
        "to_user_id": req.target_user_id,
        "status": "pending",
        "created_at": datetime.datetime.utcnow()
    }
    # await db["friend_requests"].insert_one(doc)
    return {"status": "success", "message": "Friend request sent"}

@router.post("/accept")
async def accept_friend_request(req: FriendRequest, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    # Update request status and add to friends collection
    # await db["friend_requests"].update_one(...)
    # await db["friends"].insert_one(...)
    
    # Also create a chat room
    room_id = f"room_{user_id}_{req.target_user_id}"
    # await db["chat_rooms"].insert_one(...)
    return {"status": "success", "message": "Friend request accepted"}

@router.get("/list")
async def get_friends(user_id: str = Depends(get_current_user_id)):
    # Mocking friends list for UI integration
    return [
        {
            "user_id": "test_guardian_1", 
            "username": "Mom (Guardian)", 
            "is_guardian": True,
            "room_id": f"room_{user_id}_test_guardian_1"
        },
        {
            "user_id": "test_friend_1", 
            "username": "Ana Thomas", 
            "is_guardian": False,
            "room_id": f"room_{user_id}_test_friend_1"
        }
    ]

@router.get("/requests")
async def get_friend_requests(user_id: str = Depends(get_current_user_id)):
    # Mocking requests
    return [
        {"user_id": "test_user_3", "username": "Book Club"}
    ]

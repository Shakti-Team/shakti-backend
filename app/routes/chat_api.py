from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import List
from app.database import get_database

router = APIRouter(prefix="/api/chat", tags=["Chat"])

def get_current_user_id():
    return "current_user_id"

@router.get("/rooms")
async def get_chat_rooms(user_id: str = Depends(get_current_user_id)):
    db = get_database()
    # Mocking room data
    return [
        {
            "room_id": f"room_{user_id}_test_guardian_1",
            "participant_name": "Mom (Guardian)",
            "last_message": "Are you safe?",
            "time": "now",
            "unread_count": 1,
            "is_guardian": True
        },
        {
            "room_id": f"room_{user_id}_test_friend_1",
            "participant_name": "Ana Thomas",
            "last_message": "Hey! how are you?",
            "time": "3h",
            "unread_count": 0,
            "is_guardian": False
        }
    ]

@router.get("/history/{room_id}")
async def get_chat_history(room_id: str, page: int = 1, user_id: str = Depends(get_current_user_id)):
    # Mocking history
    return [
        {
            "message_id": "msg_1",
            "sender_id": "test_guardian_1" if "guardian" in room_id else "test_friend_1",
            "content": "Hey! Are you safe?",
            "timestamp": "2023-10-27T10:00:00Z",
            "status": "read"
        },
        {
            "message_id": "msg_2",
            "sender_id": user_id,
            "content": "Yes, I am fine. Just leaving the office.",
            "timestamp": "2023-10-27T10:05:00Z",
            "status": "read"
        }
    ]

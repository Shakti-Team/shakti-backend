"""
Chat API Routes (PostgreSQL)
"""
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from typing import List, Optional
import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, desc, func

from app.database import get_db
from app.models.sql_models import ChatMessage
from app.routes.friends import get_current_user_id

router = APIRouter(prefix="/api/chat", tags=["Chat"])

@router.get("/rooms")
@router.get("/conversations")
async def get_chat_rooms(user_id: str = Depends(get_current_user_id)):
    return []

@router.get("/history/{room_id}")
async def get_chat_history(
    room_id: str,
    limit: int = 50,
    before: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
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

    formatted_msgs = []
    for m in messages:
        dt = m.created_at
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        iso_str = dt.isoformat() if dt else None
        formatted_msgs.append({
            "message_id": m.id,
            "id": m.id,
            "sender_id": m.sender_id,
            "recipient_id": m.recipient_id,
            "content": m.content,
            "message_type": m.message_type,
            "media_url": m.media_url,
            "timestamp": iso_str,
            "created_at": iso_str,
            "status": "sent"
        })

    next_cursor = formatted_msgs[-1]["message_id"] if formatted_msgs else None
    return {
        "messages": formatted_msgs,
        "next_cursor": next_cursor
    }

@router.get("/unread-counts")
async def get_chat_unread_counts(user_id: str = Depends(get_current_user_id)):
    return {"counts": {}}

@router.get("/sync/{room_id}")
async def sync_chat_history(
    room_id: str,
    limit: int = 100,
    after: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ChatMessage).where(ChatMessage.room_id == room_id)
    if after:
        a_stmt = select(ChatMessage).where(ChatMessage.id == after)
        a_res = await db.execute(a_stmt)
        a_msg = a_res.scalars().first()
        if a_msg:
            stmt = stmt.where(ChatMessage.created_at > a_msg.created_at)

    stmt = stmt.order_by(ChatMessage.created_at.asc()).limit(limit)
    res = await db.execute(stmt)
    messages = res.scalars().all()

    formatted_msgs = []
    for m in messages:
        dt = m.created_at
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        iso_str = dt.isoformat() if dt else None
        formatted_msgs.append({
            "message_id": m.id,
            "id": m.id,
            "sender_id": m.sender_id,
            "recipient_id": m.recipient_id,
            "content": m.content,
            "message_type": m.message_type,
            "media_url": m.media_url,
            "timestamp": iso_str,
            "created_at": iso_str,
            "status": "sent"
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
    return {"status": "success"}

@router.delete("/history/{room_id}")
async def clear_chat_history(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Clear all messages in the specified chat room.
    """
    stmt = delete(ChatMessage).where(ChatMessage.room_id == room_id)
    await db.execute(stmt)
    await db.commit()
    return {"status": "success", "message": "Chat history cleared successfully"}


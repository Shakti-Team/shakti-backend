import datetime
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from app.database import get_database, fetch_one, fetch_all, execute
from app.routes.friends import get_current_user_id

router = APIRouter(prefix="/api/chat", tags=["Chat"])


@router.get("/rooms")
@router.get("/conversations")
async def get_chat_rooms(user_id: str = Depends(get_current_user_id)):
    return []


@router.get("/history/{room_id}")
async def get_chat_history(room_id: str, limit: int = 50, before: Optional[str] = None, user_id: str = Depends(get_current_user_id)):
    if before:
        msg = await fetch_one("SELECT created_at FROM chat_messages WHERE message_id = $1 OR id = $1", before)
        if msg:
            messages = await fetch_all(
                "SELECT * FROM chat_messages WHERE room_id = $1 AND created_at < $2 ORDER BY created_at DESC LIMIT $3",
                room_id, msg["created_at"], limit
            )
        else:
            messages = await fetch_all(
                "SELECT * FROM chat_messages WHERE room_id = $1 ORDER BY created_at DESC LIMIT $2",
                room_id, limit
            )
    else:
        messages = await fetch_all(
            "SELECT * FROM chat_messages WHERE room_id = $1 ORDER BY created_at DESC LIMIT $2",
            room_id, limit
        )

    formatted_msgs = []
    for m in messages:
        ts = m.get("created_at")
        formatted_msgs.append({
            "message_id": m.get("message_id") or m.get("id"),
            "client_message_id": m.get("client_message_id", "") or "",
            "sender_id": m.get("sender_id", "") or "",
            "content": m.get("content", "") or "",
            "timestamp": ts.isoformat() if isinstance(ts, datetime.datetime) else str(ts or ""),
            "status": "read" if m.get("is_read") else "sent"
        })

    next_cursor = formatted_msgs[-1]["message_id"] if formatted_msgs else None

    return {
        "messages": formatted_msgs,
        "next_cursor": next_cursor
    }


@router.get("/unread-counts")
async def get_chat_unread_counts(user_id: str = Depends(get_current_user_id)):
    pattern = f"%{user_id}%"
    rows = await fetch_all(
        """SELECT room_id, COUNT(*)::int as count FROM chat_messages
           WHERE room_id LIKE $1 AND sender_id != $2 AND is_read = FALSE
           GROUP BY room_id""",
        pattern, user_id
    )
    counts = {r["room_id"]: r["count"] for r in rows}
    return {"counts": counts}


@router.get("/sync/{room_id}")
async def sync_chat_history(room_id: str, limit: int = 100, after: Optional[str] = None, user_id: str = Depends(get_current_user_id)):
    if after:
        msg = await fetch_one("SELECT created_at FROM chat_messages WHERE message_id = $1 OR id = $1", after)
        if msg:
            messages = await fetch_all(
                "SELECT * FROM chat_messages WHERE room_id = $1 AND created_at > $2 ORDER BY created_at ASC LIMIT $3",
                room_id, msg["created_at"], limit
            )
        else:
            messages = await fetch_all(
                "SELECT * FROM chat_messages WHERE room_id = $1 ORDER BY created_at ASC LIMIT $2",
                room_id, limit
            )
    else:
        messages = await fetch_all(
            "SELECT * FROM chat_messages WHERE room_id = $1 ORDER BY created_at ASC LIMIT $2",
            room_id, limit
        )

    formatted_msgs = []
    for m in messages:
        ts = m.get("created_at")
        formatted_msgs.append({
            "message_id": m.get("message_id") or m.get("id"),
            "client_message_id": m.get("client_message_id", "") or "",
            "sender_id": m.get("sender_id", "") or "",
            "content": m.get("content", "") or "",
            "timestamp": ts.isoformat() if isinstance(ts, datetime.datetime) else str(ts or ""),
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
    await execute(
        "UPDATE chat_messages SET is_read = TRUE WHERE room_id = $1 AND sender_id != $2 AND is_read = FALSE",
        room_id, user_id
    )
    return {"status": "success"}

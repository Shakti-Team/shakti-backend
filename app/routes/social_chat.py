from fastapi import APIRouter, HTTPException, Depends, Header
from typing import Optional, List
from app.database import get_database, fetch_all, execute
from app.models.social_chat import SocialChatMessage
from datetime import datetime
from app.routes.users import get_current_user_id

router = APIRouter(prefix="/api/chat", tags=["SocialChat"])


@router.get("/history/{room_id}")
async def get_chat_history(room_id: str, limit: int = 50, offset: int = 0, uid: str = Depends(get_current_user_id)):
    await execute(
        "UPDATE chat_messages SET is_read = TRUE WHERE room_id = $1 AND sender_id != $2 AND is_read = FALSE",
        room_id, uid
    )

    rows = await fetch_all(
        "SELECT * FROM chat_messages WHERE room_id = $1 ORDER BY created_at ASC OFFSET $2 LIMIT $3",
        room_id, offset, limit
    )

    messages = []
    for msg in rows:
        msg["_id"] = str(msg["id"])
        messages.append(msg)

    return {"messages": messages}


@router.get("/unread")
async def get_unread_counts(uid: str = Depends(get_current_user_id)):
    rows = await fetch_all(
        """SELECT room_id, COUNT(*)::int as count FROM chat_messages
           WHERE sender_id != $1 AND is_read = FALSE
           GROUP BY room_id""",
        uid
    )

    counts = {}
    for row in rows:
        counts[row["room_id"]] = row["count"]

    return counts

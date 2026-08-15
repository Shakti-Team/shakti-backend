from fastapi import APIRouter, Depends
from typing import Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from app.database import get_db
from app.models.sql_models import ChatMessage
from app.routes.users import get_current_user_id

router = APIRouter(prefix="/api/social_chat", tags=["SocialChat"])

@router.get("/history/{room_id}")
async def get_chat_history(room_id: str, limit: int = 50, offset: int = 0, uid: str = Depends(get_current_user_id), db: AsyncSession = Depends(get_db)):
    stmt = select(ChatMessage).where(ChatMessage.room_id == room_id).order_by(desc(ChatMessage.created_at)).offset(offset).limit(limit)
    res = await db.execute(stmt)
    messages = [m.to_dict() for m in res.scalars().all()]
    return {"messages": messages}

@router.get("/unread")
async def get_unread_counts(uid: str = Depends(get_current_user_id)):
    return {}

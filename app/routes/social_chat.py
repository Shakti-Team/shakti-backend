from fastapi import APIRouter, Depends, HTTPException
from typing import Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, or_

from app.database import get_db
from app.models.sql_models import ChatMessage, User
from app.routes.users import get_current_user_id
from app.services.chat_socket import check_chat_room_access
from app.config import settings

router = APIRouter(prefix="/api/social_chat", tags=["SocialChat"])

@router.get("/history/{room_id}")
async def get_chat_history(room_id: str, limit: int = 50, offset: int = 0, uid: str = Depends(get_current_user_id), db: AsyncSession = Depends(get_db)):
    u_stmt = select(User).where(or_(User.id == uid, User.firebase_uid == uid))
    caller = (await db.execute(u_stmt)).scalars().first()
    caller_aliases = {uid}
    if caller:
        if caller.id: caller_aliases.add(str(caller.id))
        if caller.firebase_uid: caller_aliases.add(str(caller.firebase_uid))
        if caller.phone_number: caller_aliases.add(str(caller.phone_number))

    authorized, _ = await check_chat_room_access(db, room_id, uid, caller_aliases)
    if not authorized and not settings.ALLOW_INSECURE_DEV_AUTH:
        raise HTTPException(status_code=403, detail="Unauthorized: Not a participant in this conversation")

    stmt = select(ChatMessage).where(ChatMessage.room_id == room_id).order_by(desc(ChatMessage.created_at)).offset(offset).limit(limit)
    res = await db.execute(stmt)
    messages = [m.to_dict() for m in res.scalars().all()]
    return {"messages": messages}

@router.get("/unread")
async def get_unread_counts(uid: str = Depends(get_current_user_id)):
    return {}

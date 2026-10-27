"""
AI Chatbot Assistant Routes (PostgreSQL)
"""
import uuid
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

import logging
from app.database import get_db
from app.models.sql_models import ChatMessage
from app.models.chat import ChatMessageCreate, ChatMessageDTO, ChatSessionResponse, ChatSessionCreate
from app.services.gemini_service import gemini_service
from app.services.rate_limiter import rate_limit_chatbot

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chatbot", tags=["Chatbot"])

@router.post("/sessions", response_model=ChatSessionResponse)
async def create_or_get_session(session_data: ChatSessionCreate, db: AsyncSession = Depends(get_db)):
    return {
        "_id": session_data.session_id,
        "user_id": session_data.user_id,
        "session_id": session_data.session_id,
        "messages": []
    }

@router.post("/chat")
async def chat_with_assistant(chat_data: ChatMessageCreate, db: AsyncSession = Depends(get_db)):
    if chat_data.user_id:
        await rate_limit_chatbot(chat_data.user_id)
    history = []
    try:
        # Fetch recent history safely
        stmt = select(ChatMessage).where(ChatMessage.room_id == chat_data.session_id).order_by(desc(ChatMessage.created_at)).limit(10)
        res = await db.execute(stmt)
        history_msgs = list(reversed(res.scalars().all()))
        history = [{"role": ("user" if m.sender_id == chat_data.user_id else "assistant"), "content": m.content} for m in history_msgs]
    except Exception as e:
        logger.warning(f"Chatbot history fetch warning: {e}")

    # Generate response via ultra-fast Groq LPU / Gemini
    reply = await gemini_service.generate_response(chat_data.content, history)

    # Save user message & assistant message safely
    try:
        u_msg = ChatMessage(
            room_id=chat_data.session_id,
            sender_id=chat_data.user_id,
            recipient_id="shakti_ai",
            content=chat_data.content,
            message_type="user"
        )
        a_msg = ChatMessage(
            room_id=chat_data.session_id,
            sender_id="shakti_ai",
            recipient_id=chat_data.user_id,
            content=reply,
            message_type="assistant"
        )
        db.add(u_msg)
        db.add(a_msg)
        await db.commit()
    except Exception as e:
        logger.warning(f"Chatbot DB save warning: {e}")

    return {
        "reply": reply,
        "timestamp": datetime.utcnow().isoformat(),
        "session_id": chat_data.session_id
    }

@router.get("/sessions/user/{user_id}")
async def get_user_sessions(user_id: str, db: AsyncSession = Depends(get_db)):
    return []
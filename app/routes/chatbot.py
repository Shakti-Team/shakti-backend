import uuid
import json
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends
from app.models.chat import ChatMessageCreate, ChatMessageDTO, ChatSessionResponse, ChatSessionCreate
from app.services.gemini_service import gemini_service
from app.database import get_database, fetch_one, fetch_all, execute, generate_id

router = APIRouter(prefix="/api/chatbot", tags=["Chatbot"])


@router.post("/sessions", response_model=ChatSessionResponse)
async def create_or_get_session(session_data: ChatSessionCreate, db=Depends(get_database)):
    """
    Initializes a new chatbot conversation session or retrieves it if it exists.
    """
    if db is None:
        return {
            "_id": str(uuid.uuid4()),
            "user_id": session_data.user_id,
            "session_id": session_data.session_id,
            "messages": []
        }

    session = await fetch_one(
        "SELECT * FROM chat_sessions WHERE user_id = $1 AND session_id = $2",
        session_data.user_id, session_data.session_id
    )

    if not session:
        new_id = generate_id()
        await execute(
            "INSERT INTO chat_sessions (id, user_id, session_id, messages, created_at) VALUES ($1, $2, $3, '[]'::jsonb, $4)",
            new_id, session_data.user_id, session_data.session_id, datetime.utcnow()
        )
        session = {
            "id": new_id,
            "user_id": session_data.user_id,
            "session_id": session_data.session_id,
            "messages": []
        }

    session["_id"] = str(session["id"])
    messages = session.get("messages", [])
    if isinstance(messages, str):
        try:
            messages = json.loads(messages)
        except Exception:
            messages = []
    session["messages"] = messages
    return session


@router.post("/chat")
async def chat_with_assistant(chat_data: ChatMessageCreate, db=Depends(get_database)):
    """
    Processes chat prompt using Gemini, logs conversation in PostgreSQL, and returns markdown reply.
    """
    history = []
    if db is not None:
        session = await fetch_one(
            "SELECT * FROM chat_sessions WHERE user_id = $1 AND session_id = $2",
            chat_data.user_id, chat_data.session_id
        )
        if session and session.get("messages"):
            msgs = session["messages"]
            if isinstance(msgs, str):
                try:
                    msgs = json.loads(msgs)
                except Exception:
                    msgs = []
            history = msgs

    # Call Gemini Service
    reply = await gemini_service.generate_response(chat_data.content, history)

    user_message = ChatMessageDTO(
        role="user",
        content=chat_data.content,
        timestamp=datetime.utcnow()
    )

    assistant_message = ChatMessageDTO(
        role="assistant",
        content=reply,
        timestamp=datetime.utcnow()
    )

    if db is not None:
        new_msgs = json.dumps([user_message.dict(), assistant_message.dict()], default=str)
        new_id = generate_id()
        await execute(
            """INSERT INTO chat_sessions (id, user_id, session_id, messages, created_at)
               VALUES ($1, $2, $3, $4::jsonb, NOW())
               ON CONFLICT (user_id, session_id) DO UPDATE
               SET messages = chat_sessions.messages || EXCLUDED.messages""",
            new_id, chat_data.user_id, chat_data.session_id, new_msgs
        )

    return {
        "reply": reply,
        "timestamp": assistant_message.timestamp.isoformat(),
        "session_id": chat_data.session_id
    }


@router.get("/sessions/user/{user_id}")
async def get_user_sessions(user_id: str, db=Depends(get_database)):
    """
    Retrieves all conversation sessions associated with a specific user.
    """
    if db is None:
        return []

    rows = await fetch_all(
        "SELECT * FROM chat_sessions WHERE user_id = $1 ORDER BY created_at DESC",
        user_id
    )
    sessions = []
    for doc in rows:
        doc["_id"] = str(doc["id"])
        msgs = doc.get("messages", [])
        if isinstance(msgs, str):
            try:
                msgs = json.loads(msgs)
            except Exception:
                msgs = []
        doc["messages"] = msgs
        sessions.append(doc)
    return sessions

import uuid
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends
from app.models.chat import ChatMessageCreate, ChatMessageDTO, ChatSessionResponse, ChatSessionCreate
from app.services.gemini_service import gemini_service
from app.database import get_database

router = APIRouter(prefix="/api/chatbot", tags=["Chatbot"])

@router.post("/sessions", response_model=ChatSessionResponse)
async def create_or_get_session(session_data: ChatSessionCreate, db = Depends(get_database)):
    """
    Initializes a new chatbot conversation session or retrieves it if it exists.
    """
    if db is None:
        # Mock mode if database not connected
        return {
            "_id": str(uuid.uuid4()),
            "user_id": session_data.user_id,
            "session_id": session_data.session_id,
            "messages": []
        }

    session = await db.chat_sessions.find_one({
        "user_id": session_data.user_id,
        "session_id": session_data.session_id
    })
    
    if not session:
        session = {
            "user_id": session_data.user_id,
            "session_id": session_data.session_id,
            "messages": [],
            "created_at": datetime.utcnow()
        }
        await db.chat_sessions.insert_one(session)
        # Fetch it back to get default object ID
        session = await db.chat_sessions.find_one({
            "user_id": session_data.user_id,
            "session_id": session_data.session_id
        })
    
    # Map _id to string for JSON serialization
    session["_id"] = str(session["_id"])
    return session

@router.post("/chat")
async def chat_with_assistant(chat_data: ChatMessageCreate, db = Depends(get_database)):
    """
    Processes chat prompt using Gemini, logs conversation in MongoDB, and returns markdown reply.
    """
    # Fetch chat session history
    history = []
    if db is not None:
        session = await db.chat_sessions.find_one({
            "user_id": chat_data.user_id,
            "session_id": chat_data.session_id
        })
        if session:
            history = session.get("messages", [])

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
        # Log to MongoDB
        await db.chat_sessions.update_one(
            {"user_id": chat_data.user_id, "session_id": chat_data.session_id},
            {
                "$push": {
                    "messages": {
                        "$each": [user_message.dict(), assistant_message.dict()]
                    }
                }
            },
            upsert=True
        )

    # Return response payload
    return {
        "reply": reply,
        "timestamp": assistant_message.timestamp.isoformat(),
        "session_id": chat_data.session_id
    }

@router.get("/sessions/user/{user_id}")
async def get_user_sessions(user_id: str, db = Depends(get_database)):
    """
    Retrieves all conversation sessions associated with a specific user.
    """
    if db is None:
        return []

    cursor = db.chat_sessions.find({"user_id": user_id}).sort("created_at", -1)
    sessions = []
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        sessions.append(doc)
    return sessions
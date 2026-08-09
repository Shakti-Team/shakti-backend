import logging
from typing import Optional
from fastapi import FastAPI
from fastapi import File, Form, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.database import connect_to_mongo, close_mongo_connection
from app.routes import (
    chatbot,
    voice,
    agent_call,
    evidence,
    alerts,
    community,
    voice_stream,
    social,
    ws,
    location,
    social_chat,
    friends,
    chat_api,
    users,
    documents,
    safety,
    device,
)
from app.services.gemini_service import gemini_service
# pyrefly: ignore [missing-import]
import socketio
from app.services.chat_socket import sio


# Setup Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Shakti Safety App Backend",
    description="FastAPI Backend for Shakti: AI-Powered Women Safety Application",
    version="1.0.0",
)

# Configure CORS for Flutter client connectivity (Web and Emulator)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Register Database Connection Events
@app.on_event("startup")
async def startup_db_client():
    try:
        await connect_to_mongo()
        # Initialize indexes for scalability
        from app.database import get_database
        db = get_database()
        if db is not None:
            await db.safety_events.create_index([("child_id", 1), ("created_at", -1)])
            await db.safety_events.create_index([("parent_id", 1), ("created_at", -1)])
            await db.safety_events.create_index("event_id", unique=True)
            await db.safety_events.create_index("event_type")
            await db.device_statuses.create_index([("child_id", 1), ("device_id", 1)], unique=True)
            await db.geofence_states.create_index([("child_id", 1), ("geofence_id", 1)], unique=True)
            await db.vehicle_tracking_state.create_index("child_id", unique=True)
            logger.info("Child safety monitoring database indexes initialized successfully.")
    except Exception as e:
        logger.error(f"Startup MongoDB connection/index error: {e}")


@app.on_event("shutdown")
async def shutdown_db_client():
    await close_mongo_connection()


import os
from fastapi.staticfiles import StaticFiles

# Register Router Modules
app.include_router(chatbot.router)
app.include_router(voice.router)
app.include_router(voice_stream.router)
app.include_router(agent_call.router)
app.include_router(evidence.router)
app.include_router(alerts.router)
app.include_router(community.router)
app.include_router(social.router)
app.include_router(ws.router)
app.include_router(location.router)
app.include_router(social_chat.router)
app.include_router(friends.router)
app.include_router(chat_api.router)
app.include_router(users.router)

app.include_router(documents.router)
app.include_router(safety.router)
app.include_router(device.router)


# Create local uploads folder if it doesn't exist
UPLOAD_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "uploads"
)
if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)

# Mount local uploads directory to serve files statically
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

# Mount Socket.IO App
socket_app = socketio.ASGIApp(sio)
app.mount("/", socket_app)  # Mount at root so /socket.io path works natively


@app.get("/", tags=["Health"])
async def root_health_check():
    """
    General service health check route.
    """
    return {
        "status": "online",
        "service": "Shakti Safety Backend",
        "version": "1.0.0",
        "database_configured": settings.MONGODB_URI != "mongodb://localhost:27017",
        "gemini_api_active": bool(settings.GEMINI_API_KEY),
        "groq_tts_active": bool(settings.GROQ_API_KEY),
        "elevenlabs_active": bool(settings.ELEVENLABS_API_KEY),
        "cloudflare_r2_active": bool(settings.R2_ACCESS_KEY_ID),
        "local_uploads_active": True,
    }


@app.post("/chat", tags=["Chatbot"])
async def legacy_chat_compat(
    request: Request,
    file: Optional[UploadFile] = File(default=None),
    message_form: Optional[str] = Form(default=None, alias="message"),
):
    """
    Backward-compatible endpoint for the Flutter app's older /chat calls.
    Accepts JSON {"message": "..."} or multipart file uploads with a message.
    """
    message = message_form
    if message is None:
        try:
            payload = await request.json()
            message = payload.get("message") or payload.get("content")
        except Exception:
            message = None

    if not message or not message.strip():
        message = "The user uploaded evidence. Review it and give calm safety guidance."

    if file is not None:
        message = (
            f"{message}\n\nThe user attached a file named {file.filename}. "
            "Acknowledge the attachment and give useful safety next steps."
        )

    reply = await gemini_service.generate_response(message)
    return {"reply": reply}

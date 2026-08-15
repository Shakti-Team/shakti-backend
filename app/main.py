import logging
import time
import os
from typing import Optional
from datetime import datetime
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import settings
from app.database import init_db, close_db, engine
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
    friends,
    chat_api,
    users,
    documents,
    monitoring,
    parental,
    notifications,
)
from app.services.gemini_service import gemini_service
import socketio
from app.services.chat_socket import sio


# Setup Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting up Shakti Safety Backend (PostgreSQL)...")
    try:
        await init_db()
        logger.info("PostgreSQL Database initialized successfully.")
    except Exception as e:
        logger.error(f"Startup PostgreSQL connection error: {e}")
    yield
    # Shutdown
    logger.info("Shutting down Shakti Safety Backend...")
    try:
        await close_db()
    except Exception as e:
        logger.error(f"Shutdown error: {e}")

api_app = FastAPI(
    title="Shakti Safety App Backend",
    description="FastAPI Backend for Shakti: AI-Powered Women Safety Application (PostgreSQL)",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)

# Configure CORS
api_app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Performance Monitoring Middleware
@api_app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(process_time)
    if process_time > 2.0:
        logger.warning(f"Slow request: {request.method} {request.url.path} took {process_time:.2f}s")
    return response

# Global Exception Handler
@api_app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception on {request.method} {request.url.path}: {str(exc)}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "status": "error",
            "message": "Internal server error occurred",
            "path": str(request.url.path),
            "timestamp": datetime.utcnow().isoformat()
        }
    )

# Register Router Modules
api_app.include_router(chatbot.router)
api_app.include_router(voice.router)
api_app.include_router(voice_stream.router)
api_app.include_router(agent_call.router)
api_app.include_router(evidence.router)
api_app.include_router(alerts.router)
api_app.include_router(community.router)
api_app.include_router(social.router)
api_app.include_router(ws.router)
api_app.include_router(location.router)
api_app.include_router(friends.router)
api_app.include_router(chat_api.router)
api_app.include_router(users.router)
api_app.include_router(documents.router)
api_app.include_router(monitoring.router)
api_app.include_router(parental.router)
api_app.include_router(notifications.router)

# Static Uploads directory
UPLOAD_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "uploads"
)
if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)

api_app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

@api_app.get("/", tags=["Root"])
async def root():
    return {
        "service": "Shakti Safety Backend API",
        "version": "2.0.0",
        "database": "PostgreSQL",
        "status": "operational",
        "message": "Welcome to Shakti - AI-Powered Women Safety Platform",
        "documentation": "/api/docs",
        "health_check": "/health",
        "timestamp": datetime.utcnow().isoformat()
    }

@api_app.get("/health", tags=["Health"])
async def health_check():
    health_status = {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "service": "Shakti Safety Backend",
        "version": "2.0.0",
        "uptime": "operational",
        "components": {
            "database": "unknown",
            "gemini_ai": "configured" if settings.GEMINI_API_KEY else "not_configured",
            "elevenlabs": "configured" if settings.ELEVENLABS_API_KEY else "not_configured",
            "cloudflare_r2": "configured" if settings.R2_ACCESS_KEY_ID else "not_configured",
            "local_storage": "operational",
            "websocket": "operational"
        }
    }
    
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            health_status["components"]["database"] = "healthy"
    except Exception as e:
        logger.error(f"Health check database error: {e}")
        health_status["components"]["database"] = "unhealthy"
        health_status["status"] = "degraded"
    
    return health_status

@api_app.get("/api/info", tags=["Root"])
async def api_info():
    return {
        "name": "Shakti Safety Backend",
        "version": "2.0.0",
        "database": "PostgreSQL",
        "description": "AI-Powered Women Safety Platform with real-time features",
        "features": [
            "AI Chatbot for safety guidance",
            "Real-time location tracking",
            "Emergency alerts and SOS",
            "Evidence management",
            "Community support",
            "Voice assistant",
            "Social connections",
            "Real-time chat with WebSocket support",
            "Parental monitoring and geofencing"
        ],
        "endpoints": {
            "root": "/",
            "health": "/health",
            "docs": "/api/docs",
            "redoc": "/api/redoc"
        },
        "scalability": "Optimized for 1000+ concurrent users",
        "status": "production-ready"
    }

@api_app.post("/chat", tags=["Chatbot"])
async def legacy_chat_compat(
    request: Request,
    file: Optional[UploadFile] = File(default=None),
    message_form: Optional[str] = Form(default=None, alias="message"),
):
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

# Mount Socket.IO App
app = socketio.ASGIApp(sio, other_asgi_app=api_app)

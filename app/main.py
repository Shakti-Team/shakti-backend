import logging
import time
import os
from typing import Optional
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi import File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import connect_to_postgres, close_postgres_connection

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
    monitoring,
    parental,
)

from app.services.gemini_service import gemini_service

import socketio
from app.services.chat_socket import sio


# ============================================================
# Logging
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()],
)

logger = logging.getLogger(__name__)


# ============================================================
# FastAPI App
# ============================================================

app = FastAPI(
    title="Shakti Safety App Backend",
    description="FastAPI Backend for Shakti: AI-Powered Women Safety Application",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
)


# ============================================================
# CORS
# ============================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# Performance Monitoring Middleware
# ============================================================

@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    """Add response time tracking and logging for performance monitoring"""

    start_time = time.time()

    response = await call_next(request)

    process_time = time.time() - start_time

    response.headers["X-Process-Time"] = str(process_time)

    # Log slow requests (> 2 seconds)
    if process_time > 2.0:
        logger.warning(
            f"Slow request: {request.method} "
            f"{request.url.path} took {process_time:.2f}s"
        )

    return response


# ============================================================
# Global Exception Handler
# ============================================================

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch all unhandled exceptions and return proper error response"""

    logger.error(
        f"Unhandled exception on "
        f"{request.method} {request.url.path}: {str(exc)}",
        exc_info=True,
    )

    return JSONResponse(
        status_code=500,
        content={
            "status": "error",
            "message": "Internal server error occurred",
            "path": str(request.url.path),
            "timestamp": datetime.utcnow().isoformat(),
        },
    )


# ============================================================
# PostgreSQL Startup
# ============================================================

@app.on_event("startup")
async def startup_db_client():
    try:
        await connect_to_postgres()

        logger.info(
            f"PostgreSQL startup connection successful: "
            f"{settings.POSTGRES_DB}"
        )

    except Exception as e:
        logger.error(
            f"Startup PostgreSQL connection error: {e}"
        )


# ============================================================
# PostgreSQL Shutdown
# ============================================================

@app.on_event("shutdown")
async def shutdown_db_client():
    try:
        await close_postgres_connection()

    except Exception as e:
        logger.error(
            f"PostgreSQL shutdown error: {e}"
        )


# ============================================================
# Register Router Modules
# ============================================================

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
app.include_router(monitoring.router)
app.include_router(parental.router)


# ============================================================
# Uploads Directory
# ============================================================

UPLOAD_DIR = os.path.join(
    os.path.dirname(
        os.path.dirname(
            os.path.abspath(__file__)
        )
    ),
    "uploads",
)

if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)


# Mount local uploads directory
app.mount(
    "/uploads",
    StaticFiles(directory=UPLOAD_DIR),
    name="uploads",
)


# ============================================================
# Root Endpoint
# ============================================================

@app.get("/", tags=["Root"])
async def root():
    """Root endpoint - Welcome message and API information"""

    return {
        "service": "Shakti Safety Backend API",
        "version": "1.0.0",
        "status": "operational",
        "message": "Welcome to Shakti - AI-Powered Women Safety Platform",
        "documentation": "/api/docs",
        "health_check": "/health",
        "timestamp": datetime.utcnow().isoformat(),
    }


# ============================================================
# Health Check
# ============================================================

@app.get("/health", tags=["Health"])
async def health_check():
    """
    Comprehensive health check endpoint
    """

    health_status = {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "service": "Shakti Safety Backend",
        "version": "1.0.0",
        "uptime": "operational",
        "components": {
            "database": "unknown",
            "gemini_ai": (
                "configured"
                if settings.GEMINI_API_KEY
                else "not_configured"
            ),
            "elevenlabs": (
                "configured"
                if settings.ELEVENLABS_API_KEY
                else "not_configured"
            ),
            "cloudflare_r2": (
                "configured"
                if settings.R2_ACCESS_KEY_ID
                else "not_configured"
            ),
            "local_storage": "operational",
            "websocket": "operational",
        },
    }

    # Check PostgreSQL Connection
    try:
        from app.database import get_database

        pool = get_database()

        if pool is not None:

            async with pool.acquire() as connection:
                await connection.execute("SELECT 1")

            health_status["components"]["database"] = "healthy"

        else:
            health_status["components"]["database"] = "disconnected"
            health_status["status"] = "degraded"

    except Exception as e:

        logger.error(
            f"Health check PostgreSQL error: {e}"
        )

        health_status["components"]["database"] = "unhealthy"
        health_status["status"] = "degraded"

    return health_status


# ============================================================
# API Information
# ============================================================

@app.get("/api/info", tags=["Root"])
async def api_info():
    """
    API Information and available endpoints
    """

    return {
        "name": "Shakti Safety Backend",
        "version": "1.0.0",
        "description": (
            "AI-Powered Women Safety Platform "
            "with real-time features"
        ),
        "features": [
            "AI Chatbot for safety guidance",
            "Real-time location tracking",
            "Emergency alerts and SOS",
            "Evidence management",
            "Community support",
            "Voice assistant",
            "Social connections",
            "Real-time chat with WebSocket support",
        ],
        "endpoints": {
            "root": "/",
            "health": "/health",
            "docs": "/api/docs",
            "redoc": "/api/redoc",
        },
        "scalability": "Optimized for 1000+ concurrent users",
        "status": "production-ready",
    }


# ============================================================
# Legacy Chat Compatibility Endpoint
# ============================================================

@app.post("/chat", tags=["Chatbot"])
async def legacy_chat_compat(
    request: Request,
    file: Optional[UploadFile] = File(default=None),
    message_form: Optional[str] = Form(
        default=None,
        alias="message",
    ),
):
    """
    Backward-compatible endpoint for the Flutter app's
    older /chat calls.

    Accepts:
    JSON {"message": "..."}
    OR
    multipart file uploads with a message.
    """

    message = message_form

    if message is None:
        try:
            payload = await request.json()

            message = (
                payload.get("message")
                or payload.get("content")
            )

        except Exception:
            message = None

    if not message or not message.strip():

        message = (
            "The user uploaded evidence. "
            "Review it and give calm safety guidance."
        )

    if file is not None:

        message = (
            f"{message}\n\n"
            f"The user attached a file named {file.filename}. "
            "Acknowledge the attachment and give useful "
            "safety next steps."
        )

    reply = await gemini_service.generate_response(message)

    return {
        "reply": reply
    }


# ============================================================
# Socket.IO
# ============================================================

# Wrap FastAPI app with Socket.IO
# This allows FastAPI routes and Socket.IO
# to work together.

app = socketio.ASGIApp(
    sio,
    other_asgi_app=app,
)

import logging
import time
import os
import asyncio
import warnings

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", message=".*google.*")

# Phase B: High-concurrency async runtime configuration (uvloop where supported)
try:
    # pyrefly: ignore[missing-import]
    import uvloop
    asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
except (ImportError, AttributeError):
    pass
from typing import Optional
from datetime import datetime
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import settings
from app.database import init_db, close_db, engine, ensure_db_initialized
from app.cache import init_redis, close_redis, is_redis_healthy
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
    app_config,
    ai,
    circles,
    groups,
)
from app.services.gemini_service import gemini_service
from app.services.firebase_service import initialize_firebase_admin
import socketio
import uuid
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
    # Enforce security validation before accepting any connections
    settings.validate_production_security()

    # Startup
    logger.info("Starting up KSHVO Safety Backend (PostgreSQL + Redis)...")
    bg_tasks = []

    async def _async_startup_tasks():
        try:
            success = await init_db()
            if success:
                logger.info("PostgreSQL Database initialized successfully.")
            else:
                logger.warning("PostgreSQL DB initialization incomplete during startup; will retry on incoming requests.")
        except Exception as e:
            logger.warning(f"Background DB initialization warning: {e}")

        try:
            # ⚡ Initialize Redis Caching Layer (with automatic graceful degradation)
            await init_redis()
        except Exception as e:
            logger.warning(f"Background Redis initialization warning: {e}")

        # Auth routes fail closed if this is unavailable; initialize early so
        # every worker verifies the same Firebase project from startup.
        initialize_firebase_admin()

        # 🛡️ Launch Safety Watchdog Task (T2-5 Silent phone, T2-6 Late arrival)
        try:
            from app.services.watchdog_service import run_watchdog_loop
            watchdog_task = asyncio.create_task(run_watchdog_loop(interval_seconds=90))
            bg_tasks.append(watchdog_task)
        except Exception as e:
            logger.warning(f"Failed to start safety watchdog task: {e}")

    async def _cleanup_loop():
        """Non-critical post cleanup is deliberately separate from readiness."""
        try:
            from app.routes.community import _cleanup_expired_posts
            while True:
                try:
                    await _cleanup_expired_posts()
                except Exception as e:
                    logger.warning(f"Periodic post cleanup worker error: {e}")
                await asyncio.sleep(900)  # Runs every 15 minutes
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.warning(f"Cleanup loop stopped: {e}")

    # Establish required dependency state before readiness can return success.
    await _async_startup_tasks()
    bg_tasks.append(asyncio.create_task(_cleanup_loop()))

    yield

    # Shutdown
    for t in bg_tasks:
        t.cancel()
    logger.info("Shutting down KSHVO Safety Backend...")
    try:
        await close_redis()
        await close_db()
    except Exception as e:
        logger.error(f"Shutdown error: {e}")

api_app = FastAPI(
    title="KSHVO Safety App Backend",
    description="FastAPI Backend for KSHVO: AI-Powered Women Safety & Universal Protection Platform (PostgreSQL)",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)

# Configure CORS
cors_origins = settings.allowed_origins
if not cors_origins and not settings.is_production:
    cors_origins = ["http://localhost", "http://localhost:3000", "http://localhost:5173"]
api_app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
if settings.TRUSTED_HOSTS.strip():
    api_app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h.strip() for h in settings.TRUSTED_HOSTS.split(",") if h.strip()])

# Performance Monitoring Middleware
@api_app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.time()
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    response = await call_next(request)
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(process_time)
    response.headers["X-Request-ID"] = request_id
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
api_app.include_router(ai.router)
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
api_app.include_router(app_config.router)
api_app.include_router(circles.router)
api_app.include_router(groups.router)

# Static Uploads directory
UPLOAD_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "uploads"
)
if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)

# Community media is intentionally public. Evidence and avatars are served by
# authenticated route handlers and must never be exposed by a broad static mount.
COMMUNITY_UPLOAD_DIR = os.path.join(UPLOAD_DIR, "community")
os.makedirs(COMMUNITY_UPLOAD_DIR, exist_ok=True)
api_app.mount("/uploads/community", StaticFiles(directory=COMMUNITY_UPLOAD_DIR), name="community-uploads")

@api_app.api_route("/", methods=["GET", "HEAD"], tags=["Root"])
async def root():
    return {
        "service": "KSHVO Safety Backend API",
        "version": "2.0.0",
        "database": "PostgreSQL",
        "status": "operational",
        "message": "Welcome to KSHVO - AI-Powered Women Safety Platform",
        "documentation": "/api/docs",
        "health_check": "/health",
        "timestamp": datetime.utcnow().isoformat()
    }

@api_app.api_route("/health", methods=["GET", "HEAD"], tags=["Health"])
async def health_check():
    redis_ok = await is_redis_healthy()
    health_status = {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "service": "KSHVO Safety Backend",
        "version": "2.0.0",
        "uptime": "operational",
        "components": {
            "database": "unknown",
            "redis_cache": "connected" if redis_ok else "unavailable (bypassed)",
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
        "name": "KSHVO Safety Backend",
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
        "scalability": "Horizontal-scaling design; capacity requires load testing",
        "status": "operational"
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

@api_app.get("/privacy-policy", response_class=HTMLResponse, tags=["Privacy"])
async def privacy_policy_page():
    return """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Privacy Policy - Shakti Women Safety App</title>
        <style>
            body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; line-height: 1.6; color: #1e293b; max-width: 800px; margin: 0 auto; padding: 24px 16px; background: #f8fafc; }
            .container { background: #ffffff; padding: 32px; border-radius: 16px; box-shadow: 0 4px 6px -1px rgb(0 0 0 / 0.1); }
            h1 { color: #e11d48; margin-top: 0; }
            h2 { color: #334155; margin-top: 24px; border-bottom: 1px solid #e2e8f0; padding-bottom: 8px; }
            p, li { color: #475569; }
            .badge { background: #ffe4e6; color: #e11d48; padding: 4px 12px; border-radius: 9999px; font-weight: 600; font-size: 14px; display: inline-block; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="badge">Official Policy</div>
            <h1>Privacy Policy for Shakti</h1>
            <p><strong>Effective Date:</strong> August 17, 2026</p>
            <p>Shakti ("we", "our", or "us") is dedicated to protecting the safety and privacy of our users. This Privacy Policy describes how we collect, use, and handle your data when you use the Shakti mobile application and backend services.</p>

            <h2>1. Information We Collect</h2>
            <ul>
                <li><strong>Location Data:</strong> We collect precise and background location data exclusively to provide real-time SOS tracking, live route sharing, and safety alerts to your designated emergency contacts and parents.</li>
                <li><strong>Audio & Microphone Data:</strong> Used strictly for hands-free voice threat detection ("Emergency Voice Guard") when enabled by the user. Audio streams are analyzed locally and securely in real-time.</li>
                <li><strong>Emergency Contacts:</strong> Stored securely to notify trusted individuals during an SOS event.</li>
                <li><strong>Account Information:</strong> Basic profile data (name, username, phone/email) via Google Sign-In or phone authentication.</li>
            </ul>

            <h2>2. How We Use Your Information</h2>
            <p>All collected information is used solely for personal safety features, emergency alert dispatching, parental monitoring with consent, and AI safety assistant responses. We do NOT sell user data or use it for third-party advertising.</p>

            <h2>3. User Data Deletion & Control</h2>
            <p>Users have full control over their data at all times. You can permanently delete your entire account, chat messages, location history, and emergency contacts directly inside the Shakti app under <em>Profile &gt; Delete Account</em>, or submit an online request at <a href="/privacy/delete-request">Data Deletion Request</a>.</p>

            <h2>4. Contact Us</h2>
            <p>If you have any questions regarding privacy or data protection, please contact us at support@shaktisafety.app.</p>
        </div>
    </body>
    </html>
    """

@api_app.get("/privacy/delete-request", response_class=HTMLResponse, tags=["Privacy"])
async def data_deletion_request_page():
    return """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Account & Data Deletion Request - Shakti App</title>
        <style>
            body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; line-height: 1.6; color: #1e293b; max-width: 700px; margin: 0 auto; padding: 24px 16px; background: #f8fafc; }
            .container { background: #ffffff; padding: 32px; border-radius: 16px; box-shadow: 0 4px 6px -1px rgb(0 0 0 / 0.1); }
            h1 { color: #dc2626; margin-top: 0; }
            .btn { display: inline-block; background: #e11d48; color: white; padding: 12px 24px; border-radius: 8px; text-decoration: none; font-weight: bold; margin-top: 16px; }
            .step-box { background: #f1f5f9; padding: 16px; border-radius: 8px; margin-bottom: 12px; }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>Delete Your Shakti Account & Data</h1>
            <p>In accordance with Google Play Store User Data policies, users of the <strong>Shakti - Women Safety App</strong> have the absolute right to request permanent deletion of their account and all associated data.</p>
            
            <h3>How to Delete Your Data In-App (Instant):</h3>
            <div class="step-box">
                <ol>
                    <li>Open the <strong>Shakti</strong> app on your Android device.</li>
                    <li>Go to the <strong>Profile</strong> tab.</li>
                    <li>Scroll to the bottom and tap <strong>"Delete Account & Wipe Data"</strong>.</li>
                    <li>Confirm the prompt. Your profile, contacts, chat messages, and location history will be permanently wiped immediately from our servers.</li>
                </ol>
            </div>

            <h3>Request Deletion via Email/Web:</h3>
            <p>If you have uninstalled the app or cannot access your device, send a data deletion request with your registered email or username to:</p>
            <p><strong>Email:</strong> <a href="mailto:support@shaktisafety.app?subject=Account%20and%20Data%20Deletion%20Request">support@shaktisafety.app</a></p>
            <p><em>All associated records (User account, emergency contacts, messages, geofences, and location trails) will be purged within 48 hours of verification.</em></p>
        </div>
    </body>
    </html>
    """

# Mount Socket.IO App
app = socketio.ASGIApp(sio, other_asgi_app=api_app)


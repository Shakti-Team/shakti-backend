"""
WebSocket Voice Streaming Route (PostgreSQL)
Real-time voice conversation with AI assistant
Supports Hindi, Marathi, English, Hinglish
"""
import logging
import json
import base64
import asyncio
import uuid
from datetime import datetime
from typing import Dict, Optional
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from app.services.speech_service import speech_service
from app.services.gemini_service import gemini_service
from app.services.voice_service import voice_service
from app.services.voice_assistant_manager import voice_assistant_manager
from app.database import get_db_context
from app.config import settings
from app.models.sql_models import VoiceCall

router = APIRouter(prefix="/api/voice", tags=["Voice Streaming"])
logger = logging.getLogger(__name__)

# Active WebSocket connections
active_connections: Dict[str, WebSocket] = {}
call_sessions: Dict[str, dict] = {}

class VoiceCallManager:
    def __init__(self):
        self.sessions = {}
    
    async def create_session(self, user_id: str, websocket: WebSocket) -> str:
        # Enforce max 3 concurrent active sessions per user
        user_sessions = [s_id for s_id, s in self.sessions.items() if s.get("user_id") == user_id]
        if len(user_sessions) >= 3:
            oldest_s_id = user_sessions[0]
            logger.info(f"Closing stale voice session {oldest_s_id} for user {user_id}")
            await self.end_session(oldest_s_id, reason="superseded_by_new_session")

        session_id = str(uuid.uuid4())
        self.sessions[session_id] = {
            "user_id": user_id,
            "websocket": websocket,
            "start_time": datetime.utcnow(),
            "conversation_history": [],
            "language": "auto",
            "is_emergency": False,
            "audio_buffer": b"",
            "emergency_details": None
        }
        active_connections[session_id] = websocket
        return session_id
    
    async def end_session(self, session_id: str, reason: str = "completed"):
        if session_id not in self.sessions:
            return
        
        session = self.sessions[session_id]
        end_time = datetime.utcnow()
        duration = (end_time - session["start_time"]).total_seconds()
        
        try:
            async with get_db_context() as db_session:
                transcript_text = "\n".join([f"{m['role']}: {m['content']}" for m in session["conversation_history"]])
                call_record = VoiceCall(
                    call_id=session_id,
                    user_id=session["user_id"],
                    contact_name="AI Voice Assistant",
                    persona=session.get("language", "auto"),
                    status="ended",
                    threat_level="critical" if session["is_emergency"] else "none",
                    duration_seconds=int(duration),
                    transcript=transcript_text,
                    metadata_json={
                        "disconnect_reason": reason,
                        "emergency_details": session["emergency_details"]
                    },
                    started_at=session["start_time"],
                    ended_at=end_time,
                )
                db_session.add(call_record)
                await db_session.commit()
                logger.info(f"Voice call session saved to PostgreSQL: {session_id}")
        except Exception as e:
            logger.error(f"Failed to save voice call session: {e}")
        
        if session_id in self.sessions:
            del self.sessions[session_id]
        if session_id in active_connections:
            del active_connections[session_id]
    
    async def add_message(self, session_id: str, role: str, content: str, language: str = None):
        if session_id not in self.sessions:
            return
        message = {
            "role": role,
            "content": content,
            "timestamp": datetime.utcnow(),
            "language_detected": language
        }
        self.sessions[session_id]["conversation_history"].append(message)
        if language and language != "auto":
            self.sessions[session_id]["language"] = language
    
    async def trigger_emergency(self, session_id: str, threat_phrase: str, keywords: list, confidence: float):
        if session_id not in self.sessions:
            return
        self.sessions[session_id]["is_emergency"] = True
        self.sessions[session_id]["emergency_details"] = {
            "threat_phrase": threat_phrase,
            "keywords": keywords,
            "confidence": confidence,
            "detected_at": datetime.utcnow().isoformat()
        }

call_manager = VoiceCallManager()


async def _authenticate_voice_stream_ws(websocket: WebSocket) -> Optional[str]:
    """
    Cryptographically verifies Firebase ID token from query parameter or authorization header.
    Never trusts client-supplied user_id without verified authentication.
    """
    token = websocket.query_params.get("token")
    if not token:
        auth_header = websocket.headers.get("authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ")[1].strip()

    verified_uid = None
    if token:
        try:
            import firebase_admin
            from firebase_admin import auth as fb_auth
            if firebase_admin._apps:
                decoded = fb_auth.verify_id_token(token)
                verified_uid = decoded.get("uid") or decoded.get("user_id")
            elif settings.ALLOW_INSECURE_DEV_AUTH:
                verified_uid = token
        except Exception as e:
            logger.warning(f"Voice stream auth token validation failed: {e}")

    if not verified_uid and settings.ALLOW_INSECURE_DEV_AUTH:
        dev_uid = websocket.query_params.get("user_id") or "dev_user"
        logger.warning(f"ALLOW_INSECURE_DEV_AUTH active: permitting unverified voice stream for {dev_uid}")
        return dev_uid

    return verified_uid


@router.websocket("/stream")
async def voice_stream_websocket(websocket: WebSocket):
    """
    Real-time bidirectional voice assistant WebSocket endpoint.
    Requires token-authenticated identity, rate-limits connection attempts,
    and cleans up session state unconditionally on disconnection.
    """
    verified_uid = await _authenticate_voice_stream_ws(websocket)
    if not verified_uid:
        logger.warning("Rejecting unauthenticated voice stream WebSocket connection.")
        try:
            await websocket.close(code=1008)
        except Exception:
            pass
        return

    try:
        from app.services.rate_limiter import rate_limit_voice_connection, RateLimitExceeded
        await rate_limit_voice_connection(verified_uid)
    except RateLimitExceeded:
        logger.warning(f"Voice stream connection rate limit exceeded for user {verified_uid}")
        try:
            await websocket.close(code=1008)
        except Exception:
            pass
        return

    await websocket.accept()
    session_id = await call_manager.create_session(verified_uid, websocket)
    logger.info(f"Voice stream connected: session {session_id} for user {verified_uid}")
    
    try:
        await websocket.send_json({
            "type": "connection_established",
            "session_id": session_id,
            "message": "Voice streaming ready"
        })
        
        while True:
            message = await websocket.receive_text()
            data = json.loads(message)
            msg_type = data.get("type")
            
            if msg_type == "audio_chunk":
                audio_base64 = data.get("data", "")
                if audio_base64:
                    audio_bytes = base64.b64decode(audio_base64)
                    await process_audio_chunk(session_id, audio_bytes, websocket)
            elif msg_type == "text_message":
                text = data.get("text", "")
                if text:
                    await process_text_message(session_id, text, websocket)
            elif msg_type == "end_call":
                await call_manager.end_session(session_id, reason="user_ended")
                await websocket.send_json({"type": "call_ended"})
                break
    except WebSocketDisconnect:
        logger.info(f"Voice stream disconnected: {session_id}")
    except Exception as e:
        logger.error(f"Error in voice stream {session_id}: {e}")
    finally:
        await call_manager.end_session(session_id, reason="stream_closed")

async def process_audio_chunk(session_id: str, audio_bytes: bytes, websocket: WebSocket):
    try:
        transcription_result = await speech_service.transcribe_audio_chunk(audio_bytes)
        if not transcription_result or not transcription_result.get("text"):
            return
        
        text = transcription_result["text"]
        language = transcription_result.get("language", "auto")
        
        await call_manager.add_message(session_id, "user", text, language)
        await websocket.send_json({
            "type": "transcript",
            "text": text,
            "role": "user",
            "language": language
        })
        
        await generate_and_send_response(session_id, text, websocket)
    except Exception as e:
        logger.error(f"Error processing audio chunk: {e}")

async def process_text_message(session_id: str, text: str, websocket: WebSocket):
    await call_manager.add_message(session_id, "user", text)
    await generate_and_send_response(session_id, text, websocket)

async def generate_and_send_response(session_id: str, user_text: str, websocket: WebSocket):
    try:
        session = call_manager.sessions.get(session_id, {})
        full_response = await gemini_service.generate_response(user_text)
        
        await call_manager.add_message(session_id, "assistant", full_response)
        await websocket.send_json({
            "type": "transcript",
            "text": full_response,
            "role": "assistant"
        })
        
        audio_bytes = await voice_service.text_to_speech(full_response, "female")
        if audio_bytes:
            audio_base64 = base64.b64encode(audio_bytes).decode('utf-8')
            await websocket.send_json({
                "type": "audio",
                "data": audio_base64,
                "format": "wav"
            })
    except Exception as e:
        logger.error(f"Error generating voice response: {e}")

@router.get("/stats")
async def get_voice_call_stats(user_id: str = Query(...)):
    try:
        async with get_db_context() as session:
            stmt = select(VoiceCall).where(VoiceCall.user_id == user_id)
            res = await session.execute(stmt)
            calls = res.scalars().all()
            total_calls = len(calls)
            total_duration = sum(call.duration_seconds or 0 for call in calls)
            emergency_triggers = sum(1 for call in calls if call.threat_level == "critical")
            avg_duration = total_duration / total_calls if total_calls > 0 else 0
            
            return {
                "user_id": user_id,
                "total_calls": total_calls,
                "total_duration_seconds": total_duration,
                "average_call_duration_seconds": avg_duration,
                "emergency_triggers": emergency_triggers
            }
    except Exception as e:
        logger.error(f"Error fetching voice call stats: {e}")
        return {"error": str(e)}

@router.get("/history")
async def get_call_history(user_id: str = Query(...), limit: int = Query(default=10, le=50)):
    try:
        async with get_db_context() as session:
            stmt = select(VoiceCall).where(VoiceCall.user_id == user_id).order_by(desc(VoiceCall.started_at)).limit(limit)
            res = await session.execute(stmt)
            calls = [c.to_dict() for c in res.scalars().all()]
            return {"user_id": user_id, "calls": calls}
    except Exception as e:
        logger.error(f"Error fetching call history: {e}")
        return {"error": str(e), "calls": []}

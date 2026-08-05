"""
WebSocket Voice Streaming Route
Real-time voice conversation with AI assistant
Supports Hindi, Marathi, English, Hinglish
"""
import logging
import json
import base64
import asyncio
import uuid
from datetime import datetime
from typing import Dict
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from app.services.speech_service import speech_service
from app.services.gemini_service import gemini_service
from app.services.voice_service import voice_service
from app.services.voice_assistant_manager import voice_assistant_manager
from app.database import get_database
from app.config import settings
from app.models.voice_call import (
    VoiceCallSession, 
    ConversationMessage, 
    EmergencyDetection
)

router = APIRouter(prefix="/api/voice", tags=["Voice Streaming"])
logger = logging.getLogger(__name__)

# Active WebSocket connections
active_connections: Dict[str, WebSocket] = {}
call_sessions: Dict[str, dict] = {}  # session_id -> session data

class VoiceCallManager:
    """Manages voice call sessions and WebSocket connections"""
    
    def __init__(self):
        self.sessions = {}
    
    async def create_session(self, user_id: str, websocket: WebSocket) -> str:
        """Create a new voice call session"""
        session_id = str(uuid.uuid4())
        
        self.sessions[session_id] = {
            "user_id": user_id,
            "websocket": websocket,
            "start_time": datetime.utcnow(),
            "conversation_history": [],
            "language": "auto",
            "is_emergency": False,
            "audio_buffer": b"",
            "mode": "assistant"
        }
        
        active_connections[session_id] = websocket
        logger.info(f"Voice call session created: {session_id} for user: {user_id}")
        
        return session_id
    
    async def close_session(self, session_id: str, reason: str = "normal"):
        """Close and save voice call session to database"""
        if session_id not in self.sessions:
            return
        
        session_data = self.sessions[session_id]
        end_time = datetime.utcnow()
        duration = (end_time - session_data["start_time"]).total_seconds()
        
        # Save to MongoDB
        try:
            db = get_database()
            voice_call_doc = {
                "user_id": session_data["user_id"],
                "session_id": session_id,
                "start_time": session_data["start_time"],
                "end_time": end_time,
                "duration_seconds": duration,
                "messages": session_data["conversation_history"],
                "language_preference": session_data["language"],
                "emergency_triggered": session_data["is_emergency"],
                "disconnect_reason": reason
            }
            
            await db.voice_calls.insert_one(voice_call_doc)
            logger.info(f"Voice call session saved: {session_id} (duration: {duration:.1f}s)")
            
        except Exception as e:
            logger.error(f"Failed to save voice call session: {e}")
        
        # Cleanup
        del self.sessions[session_id]
        if session_id in active_connections:
            del active_connections[session_id]
    
    async def add_message(
        self, 
        session_id: str, 
        role: str, 
        content: str, 
        language: str = None
    ):
        """Add a message to conversation history"""
        if session_id not in self.sessions:
            return
        
        message = {
            "role": role,
            "content": content,
            "timestamp": datetime.utcnow(),
            "language_detected": language
        }
        
        self.sessions[session_id]["conversation_history"].append(message)
        
        # Update language preference if detected
        if language and language != "auto":
            self.sessions[session_id]["language"] = language
    
    async def trigger_emergency(
        self, 
        session_id: str, 
        threat_phrase: str, 
        keywords: list, 
        confidence: float
    ):
        """Mark session as emergency and trigger alerts"""
        if session_id not in self.sessions:
            return
        
        self.sessions[session_id]["is_emergency"] = True
        
        logger.warning(
            f"🚨 EMERGENCY DETECTED in session {session_id}: '{threat_phrase}' "
            f"(confidence: {confidence:.2f})"
        )
        
        # Send emergency notification to frontend
        await self.send_to_client(session_id, {
            "type": "emergency_alert",
            "threat_phrase": threat_phrase,
            "keywords": keywords,
            "confidence": confidence,
            "action": "Call 112 immediately. Moving to public place recommended."
        })
    
    async def send_to_client(self, session_id: str, data: dict):
        """Send data to WebSocket client"""
        if session_id not in active_connections:
            return
        
        websocket = active_connections[session_id]
        try:
            await websocket.send_json(data)
        except Exception as e:
            logger.error(f"Failed to send to client {session_id}: {e}")

# Global manager instance
call_manager = VoiceCallManager()

@router.websocket("/stream")
async def voice_stream_websocket(
    websocket: WebSocket,
    user_id: str = Query(..., description="User ID for the voice call"),
    mode: str = Query(default="assistant", description="Voice mode: emergency or assistant")
):
    """
    WebSocket endpoint for real-time voice streaming
    
    Client sends: {"type": "audio", "data": "<base64_audio>"}
    Server sends: {"type": "transcript", "text": "..."} or {"type": "audio", "data": "<base64_audio>"}
    """
    await websocket.accept()
    session_id = None
    
    try:
        # Create call session
        session_id = await call_manager.create_session(user_id, websocket)
        if session_id in call_manager.sessions:
            call_manager.sessions[session_id]["mode"] = mode if mode in {"emergency", "assistant"} else "assistant"
        
        # Send welcome message
        await websocket.send_json({
            "type": "connected",
            "session_id": session_id,
            "message": "Voice call connected. Start speaking!"
        })
        
        # Main message loop
        while True:
            # Check for max call duration
            session = call_manager.sessions.get(session_id)
            if session:
                duration = (datetime.utcnow() - session["start_time"]).total_seconds()
                if duration > settings.MAX_CALL_DURATION_SECONDS:
                    await websocket.send_json({
                        "type": "timeout",
                        "message": "Call duration limit reached (30 minutes)"
                    })
                    break
            
            # Receive message from client
            try:
                data = await asyncio.wait_for(
                    websocket.receive_json(), 
                    timeout=settings.WEBSOCKET_TIMEOUT
                )
            except asyncio.TimeoutError:
                logger.info(f"WebSocket timeout for session {session_id}")
                break
            
            message_type = data.get("type")
            
            # Handle audio input
            if message_type == "audio":
                await handle_audio_input(session_id, data, websocket)
            
            # Handle text input (fallback)
            elif message_type == "text":
                await handle_text_input(session_id, data, websocket)
            
            # Handle ping/keepalive
            elif message_type == "ping":
                await websocket.send_json({"type": "pong"})
            
            # Handle client disconnect request
            elif message_type == "disconnect":
                logger.info(f"Client requested disconnect: {session_id}")
                break
            
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected: {session_id}")
    except Exception as e:
        logger.error(f"WebSocket error in session {session_id}: {e}")
    finally:
        if session_id:
            await call_manager.close_session(session_id, "client_disconnect")
        try:
            await websocket.close()
        except:
            pass

async def handle_audio_input(session_id: str, data: dict, websocket: WebSocket):
    """Process audio input from client"""
    try:
        # Decode base64 audio
        audio_base64 = data.get("data", "")
        audio_bytes = base64.b64decode(audio_base64)
        
        if len(audio_bytes) == 0:
            return
        
        # Step 1: Transcribe audio to text
        logger.info(f"Transcribing audio ({len(audio_bytes)} bytes) for session {session_id}")
        
        transcript, detected_language = await speech_service.transcribe_audio(
            audio_bytes, 
            language="auto"
        )
        
        if not transcript:
            await websocket.send_json({
                "type": "error",
                "message": "Could not understand audio. Please speak clearly."
            })
            return
        
        # Send transcript back to client
        await websocket.send_json({
            "type": "transcript",
            "text": transcript,
            "language": detected_language,
            "role": "user"
        })
        
        # Add to conversation history
        await call_manager.add_message(session_id, "user", transcript, detected_language)
        
        # Step 2: Check for threat keywords
        is_threat, matched_keywords, confidence = speech_service.detect_threat_keywords(transcript)
        
        if is_threat and confidence >= settings.EMERGENCY_CONFIDENCE_THRESHOLD:
            await call_manager.trigger_emergency(
                session_id, 
                transcript, 
                matched_keywords, 
                confidence
            )
        
        # Step 3: Generate AI response
        await generate_and_stream_response(session_id, transcript, websocket)
        
    except Exception as e:
        logger.error(f"Error handling audio input: {e}")
        await websocket.send_json({
            "type": "error",
            "message": "Failed to process audio"
        })

async def handle_text_input(session_id: str, data: dict, websocket: WebSocket):
    """Process text input from client (fallback mode)"""
    try:
        text = data.get("text", "").strip()
        if not text:
            return
        
        # Add to conversation history
        await call_manager.add_message(session_id, "user", text)
        
        # Check for threats
        is_threat, matched_keywords, confidence = speech_service.detect_threat_keywords(text)
        
        if is_threat and confidence >= settings.EMERGENCY_CONFIDENCE_THRESHOLD:
            await call_manager.trigger_emergency(session_id, text, matched_keywords, confidence)
        
        # Generate AI response
        await generate_and_stream_response(session_id, text, websocket)
        
    except Exception as e:
        logger.error(f"Error handling text input: {e}")

async def generate_and_stream_response(session_id: str, user_message: str, websocket: WebSocket):
    """Generate AI response and stream it back as text and audio"""
    try:
        # Get conversation history
        session = call_manager.sessions.get(session_id)
        if not session:
            return
        
        conversation_history = session["conversation_history"]
        
        mode = session.get("mode", "assistant")
        prompt = voice_assistant_manager.build_prompt(
            user_message,
            mode=mode,
            session_context=session.get("session_context"),
            persona=session.get("persona"),
        )

        full_response = ""
        
        await websocket.send_json({"type": "ai_thinking"})
        
        async for text_chunk in gemini_service.generate_streaming_response(
            prompt,
            conversation_history
        ):
            full_response += text_chunk
            
            # Send text chunks to client
            await websocket.send_json({
                "type": "ai_text_chunk",
                "text": text_chunk
            })
        
        # Add AI response to conversation history
        await call_manager.add_message(session_id, "assistant", full_response)
        
        # Send full transcript
        await websocket.send_json({
            "type": "transcript",
            "text": full_response,
            "role": "assistant"
        })
        
        # Generate and send audio
        await websocket.send_json({"type": "ai_speaking_start"})
        
        # Detect voice type from language
        voice_type = "female"  # Default
        
        audio_bytes = await voice_service.text_to_speech(full_response, voice_type)
        
        if audio_bytes:
            # Encode audio as base64
            audio_base64 = base64.b64encode(audio_bytes).decode('utf-8')
            
            await websocket.send_json({
                "type": "audio",
                "data": audio_base64,
                "format": "wav"
            })
        
        await websocket.send_json({"type": "ai_speaking_end"})
        
    except Exception as e:
        logger.error(f"Error generating response: {e}")
        await websocket.send_json({
            "type": "error",
            "message": "Failed to generate response"
        })

@router.get("/stats")
async def get_voice_call_stats(user_id: str = Query(...)):
    """Get voice call statistics for a user"""
    try:
        db = get_database()
        
        # Get all calls for user
        calls = await db.voice_calls.find({"user_id": user_id}).to_list(length=100)
        
        total_calls = len(calls)
        total_duration = sum(call.get("duration_seconds", 0) for call in calls)
        emergency_triggers = sum(1 for call in calls if call.get("emergency_triggered", False))
        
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
        return {
            "error": str(e)
        }

@router.get("/history")
async def get_call_history(
    user_id: str = Query(...),
    limit: int = Query(default=10, le=50)
):
    """Get recent call history for a user"""
    try:
        db = get_database()
        
        calls = await db.voice_calls.find(
            {"user_id": user_id}
        ).sort("start_time", -1).limit(limit).to_list(length=limit)
        
        # Convert ObjectId to string
        for call in calls:
            call["_id"] = str(call["_id"])
        
        return {
            "user_id": user_id,
            "calls": calls
        }
        
    except Exception as e:
        logger.error(f"Error fetching call history: {e}")
        return {
            "error": str(e),
            "calls": []
        }

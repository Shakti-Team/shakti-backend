import logging
import base64
import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException
from pydantic import BaseModel
from app.services.gemini_service import gemini_service
from app.services.voice_service import voice_service
from app.services.voice_assistant_manager import voice_assistant_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/agent-call", tags=["AI Agent Call"])

class CallTurnRequest(BaseModel):
    message: str
    user_id: str = "anonymous"
    voice_type: str = "female"  # 'female' or 'male'
    mode: str = "assistant"
    persona: str | None = None
    session_context: str | None = None

class CallTurnResponse(BaseModel):
    reply: str
    audio_base64: str  # Base64 encoded audio bytes

def _build_contextual_prompt(message: str, mode: str = "assistant", persona: str | None = None, session_context: str | None = None) -> str:
    base_prompt = voice_assistant_manager.build_prompt(
        message,
        mode=mode,
        persona=persona,
        session_context=session_context,
    )
    return (
        f"{base_prompt}\n\n"
        "Reply only as spoken text. No markdown, bullets, or headers.\n"
        "Reply in the same language as the user."
    )

@router.post("/turn", response_model=CallTurnResponse)
async def call_turn(request: CallTurnRequest):
    """
    Simulates a phone call turn. Takes user speech transcript, asks Gemini
    (using call dispatcher persona), synthesizes voice using ElevenLabs, 
    and returns text + base64 audio.
    Supports voice_type: 'female' or 'male'.
    """
    mode = "emergency" if request.mode == "emergency" else "assistant"
    contextual_prompt = _build_contextual_prompt(
        request.message,
        mode=mode,
        persona=request.persona,
        session_context=request.session_context,
    )
    
    reply = await gemini_service.generate_response(contextual_prompt)
    
    # Generate ElevenLabs TTS audio based on requested voice_type
    audio_bytes = await voice_service.text_to_speech(reply, voice_type=request.voice_type)
    
    if not audio_bytes:
        audio_base64 = ""
    else:
        audio_base64 = base64.b64encode(audio_bytes).decode("utf-8")

    return CallTurnResponse(
        reply=reply,
        audio_base64=audio_base64
    )

@router.websocket("/ws")
async def call_websocket(websocket: WebSocket):
    """
    Duplex WebSocket connection for real-time safety call agent.
    Client sends text JSON packets: {"type": "user_speech", "content": "...", "voice_type": "female"}
    Server replies with text packet followed by audio streaming base64 payload.
    """
    await websocket.accept()
    logger.info("Call WebSocket connection opened.")
    
    try:
        voice_type = "female"
        mode = "assistant"
        
        welcome_msg = "Hello, I am on the line. I'm tracking your location and listening. How can I help you?"
        welcome_audio = await voice_service.text_to_speech(welcome_msg, voice_type=voice_type)
        welcome_audio_b64 = base64.b64encode(welcome_audio).decode("utf-8") if welcome_audio else ""
        
        await websocket.send_text(json.dumps({
            "type": "agent_speech",
            "content": welcome_msg,
            "audio_base64": welcome_audio_b64
        }))

        while True:
            data = await websocket.receive_text()
            try:
                payload = json.loads(data)
                user_msg = payload.get("content", "")
                voice_type = payload.get("voice_type", "female")
                mode = payload.get("mode", "assistant")
                persona = payload.get("persona")
                session_context = payload.get("session_context")
                
                if payload.get("type") == "user_speech" and user_msg:
                    contextual_prompt = _build_contextual_prompt(
                        user_msg,
                        mode=mode,
                        persona=persona,
                        session_context=session_context,
                    )
                    reply = await gemini_service.generate_response(contextual_prompt)
                    
                    # Generate Voice
                    audio_bytes = await voice_service.text_to_speech(reply, voice_type=voice_type)
                    audio_base64 = base64.b64encode(audio_bytes).decode("utf-8") if audio_bytes else ""
                    
                    # Send response back to client
                    await websocket.send_text(json.dumps({
                        "type": "agent_speech",
                        "content": reply,
                        "audio_base64": audio_base64
                    }))
            except json.JSONDecodeError:
                await websocket.send_text(json.dumps({"type": "error", "message": "Invalid JSON payload."}))
            except Exception as e:
                logger.error(f"Error handling WebSocket message: {e}")
                await websocket.send_text(json.dumps({"type": "error", "message": str(e)}))

    except WebSocketDisconnect:
        logger.info("Call WebSocket connection disconnected.")
    except Exception as e:
        logger.error(f"WebSocket connection error: {e}")


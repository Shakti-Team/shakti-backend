import logging
import base64
import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException
from pydantic import BaseModel
from app.services.gemini_service import gemini_service
from app.services.voice_service import voice_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/agent-call", tags=["AI Agent Call"])

class CallTurnRequest(BaseModel):
    message: str
    user_id: str = "anonymous"
    voice_type: str = "female"  # 'female' or 'male'

class CallTurnResponse(BaseModel):
    reply: str
    audio_base64: str  # Base64 encoded audio bytes

# Specialized prompt for live voice assistant
CALL_AGENT_SYSTEM_PROMPT = """
You are Shakti, a best-in-class live AI voice assistant.
By default, act like a normal friendly voice chatbot: conversational, smart, warm, and useful, like Gemini Voice Assistant.
Do not make every response about safety. Answer normal questions normally.

Rules:
1. Tone: Highly conversational, human-like, warm, and natural. If the user speaks casually, reply casually. If they ask facts, answer clearly.
2. Plain spoken text only. Do not use markdown, asterisks, bullets, numbering, or headers because this reply is read aloud by TTS.
3. Keep voice replies concise by default, around one to four spoken sentences. If the user asks for detail, give a clear explanation in smooth prose.
4. Reply in the language the user speaks: Hindi, Hinglish, English, Marathi, or whatever they use.
5. Switch into safety/emergency mode only when the user clearly says they are unsafe, being followed, threatened, harassed, chased, scared, in danger, or says SOS, emergency, or I need help.
6. In emergency mode, be short and calm. Tell them to call 112 if immediate danger, move to a public well-lit place, share live location with a trusted contact, and keep evidence if safe.
"""

@router.post("/turn", response_model=CallTurnResponse)
async def call_turn(request: CallTurnRequest):
    """
    Simulates a phone call turn. Takes user speech transcript, asks Gemini
    (using call dispatcher persona), synthesizes voice using ElevenLabs, 
    and returns text + base64 audio.
    Supports voice_type: 'female' or 'male'.
    """
    # Build prompt with caller instructions
    contextual_prompt = f"{CALL_AGENT_SYSTEM_PROMPT}\nUser said: {request.message}"
    
    # Query Gemini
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
        # Default voice_type
        voice_type = "female"
        
        # Send initial welcome speech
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
                # Read dynamic voice_type from payload if provided
                voice_type = payload.get("voice_type", "female")
                
                # Check message type
                if payload.get("type") == "user_speech" and user_msg:
                    contextual_prompt = f"{CALL_AGENT_SYSTEM_PROMPT}\nUser said: {user_msg}"
                    
                    # Generate response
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


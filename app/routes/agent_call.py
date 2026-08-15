import logging
import base64
import json
import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import StreamingResponse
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
    (using call dispatcher persona), synthesizes voice using backend TTS, 
    and returns text + base64 audio.
    Supports voice_type: 'female' or 'male'.
    """
    logger.info(f"📞 Agent call turn: message='{request.message[:50]}...', voice={request.voice_type}")
    
    mode = "emergency" if request.mode == "emergency" else "assistant"
    contextual_prompt = _build_contextual_prompt(
        request.message,
        mode=mode,
        persona=request.persona,
        session_context=request.session_context,
    )
    
    # Generate AI response
    reply = await gemini_service.generate_response(contextual_prompt)
    logger.info(f"🤖 AI reply generated: {len(reply)} chars")
    
    # Generate backend TTS audio (Google Cloud Neural2 / Edge TTS / Groq / ElevenLabs)
    logger.info(f"🎙️ Generating TTS audio for voice_type={request.voice_type}")
    audio_bytes = await voice_service.text_to_speech(
        text=reply, 
        voice_type=request.voice_type,
        language="auto"  # Auto-detect Hindi/English/Marathi
    )
<<<<<<< Updated upstream
    
    if not audio_bytes or len(audio_bytes) < 1000:
=======

    if not audio_bytes or len(audio_bytes) < 100:
>>>>>>> Stashed changes
        logger.error(f"❌ TTS FAILED! Audio bytes: {len(audio_bytes) if audio_bytes else 0}")
        logger.warning("⚠️  Flutter will use device TTS as fallback")
        audio_base64 = ""
    else:
        audio_base64 = base64.b64encode(audio_bytes).decode("utf-8")
        logger.info(f"✅ Backend TTS success: {len(audio_bytes)} bytes → {len(audio_base64)} base64 chars")

    return CallTurnResponse(
        reply=reply,
        audio_base64=audio_base64
    )

@router.post("/stream")
async def call_stream(request: CallTurnRequest):
    """
    Streaming endpoint: takes user speech, asks Gemini via streaming,
    chunks the text by sentences, generates TTS for each chunk,
    and yields SSE containing JSON with base64 audio and text.
    """
    logger.info(f"📞 Agent stream request: message='{request.message[:50]}...', voice={request.voice_type}")
    
    mode = "emergency" if request.mode == "emergency" else "assistant"
    contextual_prompt = _build_contextual_prompt(
        request.message,
        mode=mode,
        persona=request.persona,
        session_context=request.session_context,
    )

    async def event_generator():
        current_sentence = ""
        try:
            async for text_chunk in gemini_service.generate_streaming_response(contextual_prompt):
                current_sentence += text_chunk
                
                # If we hit a sentence boundary, synthesize and yield
                if any(punct in current_sentence for punct in ['.', '?', '!', '\n']):
                    sentence_to_synth = current_sentence.strip()
                    current_sentence = ""
                    
                    if sentence_to_synth:
                        audio_bytes = await voice_service.text_to_speech(
                            text=sentence_to_synth, 
                            voice_type=request.voice_type,
                            language="auto"
                        )
                        audio_base64 = base64.b64encode(audio_bytes).decode("utf-8") if audio_bytes else ""
                        payload = json.dumps({"text": sentence_to_synth, "audio_base64": audio_base64})
                        yield f"data: {payload}\n\n"
                        
            # Synthesize any remaining text
            if current_sentence.strip():
                sentence_to_synth = current_sentence.strip()
                audio_bytes = await voice_service.text_to_speech(
                    text=sentence_to_synth, 
                    voice_type=request.voice_type,
                    language="auto"
                )
                audio_base64 = base64.b64encode(audio_bytes).decode("utf-8") if audio_bytes else ""
                payload = json.dumps({"text": sentence_to_synth, "audio_base64": audio_base64})
                yield f"data: {payload}\n\n"
                
        except Exception as e:
            logger.error(f"Error in streaming generation: {e}")
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
            
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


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
        
        logger.info("📞 Sending welcome message with TTS audio")
        welcome_msg = "Hello, I am on the line. I'm tracking your location and listening. How can I help you?"
        if voice_type == "local":
            welcome_audio = b""
        else:
            welcome_audio = await voice_service.text_to_speech(
                text=welcome_msg, 
                voice_type=voice_type,
                language="auto"
            )
        
        if welcome_audio and len(welcome_audio) > 1000:
            welcome_audio_b64 = base64.b64encode(welcome_audio).decode("utf-8")
            logger.info(f"✅ Welcome audio generated: {len(welcome_audio)} bytes")
        else:
            welcome_audio_b64 = ""
            logger.error("❌ Welcome audio generation failed")
        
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
                    logger.info(f"📞 WebSocket user speech: '{user_msg[:50]}...'")
                    
                    contextual_prompt = _build_contextual_prompt(
                        user_msg,
                        mode=mode,
                        persona=persona,
                        session_context=session_context,
                    )
                    reply = await gemini_service.generate_response(contextual_prompt)
                    logger.info(f"🤖 AI reply: {len(reply)} chars")
                    
                    # Generate Voice with backend TTS if not local
                    if voice_type == "local":
                        audio_bytes = b""
                    else:
                        logger.info(f"🎙️ Generating TTS audio (voice={voice_type})")
                        audio_bytes = await voice_service.text_to_speech(
                            text=reply, 
                            voice_type=voice_type,
                            language="auto"
                        )
<<<<<<< Updated upstream
                    
                    if audio_bytes and len(audio_bytes) > 1000:
=======
                    if audio_bytes and len(audio_bytes) > 100:
>>>>>>> Stashed changes
                        audio_base64 = base64.b64encode(audio_bytes).decode("utf-8")
                        logger.info(f"✅ TTS success: {len(audio_bytes)} bytes")
                    else:
                        audio_base64 = ""
                        logger.error(f"❌ TTS failed! Bytes: {len(audio_bytes) if audio_bytes else 0}")
                    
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


import logging
import base64
import json
import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from app.services.gemini_service import gemini_service
from app.services.voice_service import voice_service
from app.services.voice_assistant_manager import voice_assistant_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/agent-call", tags=["AI Agent Call"])


class CallTurnRequest(BaseModel):
    message: str
    user_id: str = "anonymous"
    voice_type: str = "female"  # 'female' or 'male'
    mode: str = "assistant"     # 'assistant', 'emergency', 'fake_call'
    persona: str | None = None  # 'mother', 'father', 'brother', 'sister', 'friend', 'police'
    session_context: str | None = None
    user_nickname: str = "बेटा"
    user_gender: str = "female"
    recent_turns: list[dict[str, str]] = Field(default_factory=list)
    personal_memories: list[str] = Field(default_factory=list)


class CallTurnResponse(BaseModel):
    reply: str
    audio_base64: str  # Base64 encoded audio bytes


def _build_contextual_prompt(request: CallTurnRequest) -> str:
    valid_mode = "fake_call" if request.mode == "fake_call" else ("emergency" if request.mode == "emergency" else "assistant")
    return voice_assistant_manager.build_prompt(
        user_message=request.message,
        mode=valid_mode,
        persona=request.persona,
        session_context=request.session_context,
        user_nickname=request.user_nickname,
        user_gender=request.user_gender,
        recent_turns=request.recent_turns,
        personal_memories=request.personal_memories,
    )


@router.post("/turn", response_model=CallTurnResponse)
async def call_turn(request: CallTurnRequest):
    """
    Simulates a phone call turn. Takes user speech transcript, asks Gemini
    (using call dispatcher persona), synthesizes voice using backend TTS, 
    and returns text + base64 audio.
    """
    logger.info(f"📞 Agent call turn: mode={request.mode}, persona={request.persona}, msg='{request.message[:40]}...'")
    
    contextual_prompt = _build_contextual_prompt(request)
    
    # Generate AI response
    reply = await gemini_service.generate_response(contextual_prompt)
    clean_reply = reply.replace('"', '').replace('*', '').replace('#', '').strip()
    logger.info(f"🤖 AI reply: {clean_reply}")
    
    # Generate backend TTS audio (Google Cloud Chirp3-HD / Neural2)
    audio_bytes = await voice_service.text_to_speech(
        text=clean_reply, 
        voice_type=request.voice_type,
        language="auto"
    )
    if not audio_bytes or len(audio_bytes) < 100:
        logger.warning("⚠️ Backend TTS empty, Flutter will use local TTS fallback")
        audio_base64 = ""
    else:
        audio_base64 = base64.b64encode(audio_bytes).decode("utf-8")
        logger.info(f"✅ Backend TTS success: {len(audio_bytes)} bytes")

    return CallTurnResponse(
        reply=clean_reply,
        audio_base64=audio_base64
    )


@router.post("/stream")
async def call_stream(request: CallTurnRequest):
    """
    Streaming endpoint: takes user speech, asks Gemini via streaming,
    chunks the text by sentences, generates TTS for each chunk,
    and yields SSE containing JSON with base64 audio and text.
    """
    logger.info(f"📞 Agent stream request: mode={request.mode}, persona={request.persona}")
    contextual_prompt = _build_contextual_prompt(request)

    async def event_generator():
        current_sentence = ""
        try:
            async for text_chunk in gemini_service.generate_streaming_response(contextual_prompt):
                current_sentence += text_chunk
                
                # If we hit a sentence boundary, synthesize and yield
                if any(punct in current_sentence for punct in ['.', '?', '!', '।', '\n']):
                    sentence_to_synth = current_sentence.replace('"', '').replace('*', '').replace('#', '').strip()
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
                sentence_to_synth = current_sentence.replace('"', '').replace('*', '').replace('#', '').strip()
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
    """
    await websocket.accept()
    logger.info("Call WebSocket connection opened.")
    
    client_obj = getattr(websocket, "client", None)
    client_host = getattr(client_obj, "host", None)
    if client_host:
        try:
            from app.services.rate_limiter import rate_limit_voice_connection, RateLimitExceeded
            await rate_limit_voice_connection(client_host)
        except RateLimitExceeded:
            await websocket.send_text(json.dumps({"type": "error", "message": "Too many voice assistant connection requests. Please retry in 1 minute."}))
            try:
                await websocket.close(code=1008)
            except Exception:
                await websocket.close()
            return

    try:
        while True:
            data = await websocket.receive_text()
            try:
                payload = json.loads(data)
                user_msg = payload.get("content", "")
                voice_type = payload.get("voice_type", "female")
                mode = payload.get("mode", "assistant")
                persona = payload.get("persona")
                user_nickname = payload.get("user_nickname", "बेटा")
                user_gender = payload.get("user_gender", "female")
                recent_turns = payload.get("recent_turns", [])
                personal_memories = payload.get("personal_memories", [])
                
                if payload.get("type") == "user_speech" and user_msg:
                    req_obj = CallTurnRequest(
                        message=user_msg,
                        voice_type=voice_type,
                        mode=mode,
                        persona=persona,
                        session_context=payload.get("session_context"),
                        user_nickname=user_nickname,
                        user_gender=user_gender,
                        recent_turns=recent_turns,
                        personal_memories=personal_memories,
                    )
                    contextual_prompt = _build_contextual_prompt(req_obj)
                    reply = await gemini_service.generate_response(contextual_prompt)
                    clean_reply = reply.replace('"', '').replace('*', '').replace('#', '').strip()
                    logger.info(f"🤖 AI reply: {clean_reply}")
                    
                    # Generate Voice with backend TTS
                    audio_bytes = await voice_service.text_to_speech(
                        text=clean_reply, 
                        voice_type=voice_type,
                        language="auto"
                    )
                    audio_base64 = base64.b64encode(audio_bytes).decode("utf-8") if audio_bytes and len(audio_bytes) > 100 else ""
                    
                    # Send response back to client
                    await websocket.send_text(json.dumps({
                        "type": "agent_speech",
                        "content": clean_reply,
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



"""
Central AI Assistant Route
Unified entry point for all frontend AI requests (Chatbot, Voice Assistant, Fake Call, Safety)
"""
import logging
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel, Field
from app.services.ai_service import ai_service
from app.routes.users import extract_firebase_claims

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ai", tags=["Shakti AI Central"])


class AIAssistantRequest(BaseModel):
    message: Optional[str] = Field(None, description="User voice transcript or text query")
    prompt: Optional[str] = Field(None, description="Alias for message")
    conversation_id: Optional[str] = "default_session"
    user_id: Optional[str] = "anonymous"
    language: Optional[str] = "auto"
    mode: Optional[str] = "assistant"  # 'assistant', 'voice_assistant', 'fake_call', 'safety', 'fast_command'
    persona: Optional[str] = None      # 'mother', 'father', 'brother', 'sister', 'police', 'friend'
    user_nickname: Optional[str] = "बेटा"
    user_gender: Optional[str] = "female"
    input_type: Optional[str] = "text" # 'text' or 'voice'
    include_audio: Optional[bool] = False
    recent_turns: List[Dict[str, str]] = Field(default_factory=list)
    personal_memories: List[str] = Field(default_factory=list)


class AIAssistantResponse(BaseModel):
    success: bool = True
    type: str = "assistant_response"   # 'assistant_response' or 'assistant_action'
    message: str
    language: str = "auto"
    audio_base64: Optional[str] = ""
    action: Optional[Dict[str, Any]] = None
    conversation_id: str = "default_session"


@router.post("/assistant", response_model=AIAssistantResponse)
async def assistant_endpoint(
    request: AIAssistantRequest,
    authorization: Optional[str] = Header(None),
):
    """
    Central AI Intelligence Endpoint for Shakti.
    Handles context loading, tool execution, safety intent, model routing,
    and structured response synthesis.
    """
    clean_message = (request.message or request.prompt or "").strip()
    if not clean_message:
        raise HTTPException(status_code=400, detail="Message or prompt is required")

    claims = extract_firebase_claims(authorization=authorization)
    effective_user_id = claims.get("uid") or "anonymous"

    try:
        result = await ai_service.process_request(
            message=clean_message,
            user_id=effective_user_id,
            conversation_id=request.conversation_id,
            language=request.language or "auto",
            mode=request.mode or "assistant",
            persona=request.persona,
            user_nickname=request.user_nickname or "बेटा",
            user_gender=request.user_gender or "female",
            include_audio=request.include_audio or (request.input_type == "voice"),
            recent_turns=request.recent_turns,
            personal_memories=request.personal_memories,
        )
        return result
    except Exception as e:
        logger.error(f"Error in /api/ai/assistant: {e}", exc_info=True)
        return AIAssistantResponse(
            success=False,
            type="assistant_response",
            message="मैं आपकी पूरी सहायता करने के लिए तैयार हूँ।",
            language=request.language or "auto",
            conversation_id=request.conversation_id or "default_session"
        )


class FakeCallTurnRequest(BaseModel):
    message: str = Field(..., description="User latest utterance on fake call")
    call_id: Optional[str] = "call_session"
    role: Optional[str] = "mom"       # 'mom' or 'dad'
    language: Optional[str] = "hinglish"
    recent_turns: List[Dict[str, str]] = Field(default_factory=list)
    include_audio: Optional[bool] = True


class FakeCallTurnResponse(BaseModel):
    success: bool = True
    text: str
    audio_base64: Optional[str] = ""
    call_state: str = "listening"


@router.post("/fake-call/respond", response_model=FakeCallTurnResponse)
async def fake_call_respond_endpoint(request: FakeCallTurnRequest):
    """
    Dedicated Fake Call Turn Engine.
    Enforces real parent personality, 3-10 words brevity, context memory, and audio.
    """
    from app.services.fake_call_service import fake_call_service

    try:
        res = await fake_call_service.generate_turn_response(
            message=request.message,
            role=request.role or "mom",
            language=request.language or "hinglish",
            call_id=request.call_id,
            recent_turns=request.recent_turns,
            include_audio=request.include_audio if request.include_audio is not None else True
        )
        return FakeCallTurnResponse(**res)
    except Exception as e:
        logger.error(f"Error in /api/ai/fake-call/respond: {e}", exc_info=True)
        fallback_text = "Haan beta, kahan ho?" if (request.role or "").lower() == "mom" else "Kahan ho?"
        return FakeCallTurnResponse(
            success=True,
            text=fallback_text,
            audio_base64="",
            call_state="listening"
        )


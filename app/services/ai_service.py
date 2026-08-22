"""
Shakti Central AI Service
Master Orchestrator for all AI processing on the backend:
- Chatbot conversations
- Voice Assistant & commands
- Fake Call live dialogues
- Safety & Emergency analysis
- Server-side TTS synthesis
"""
import logging
import base64
from typing import Dict, Any, Optional, List
from app.services.context_service import context_service
from app.services.ai_router import ai_router
from app.services.voice_assistant_manager import voice_assistant_manager
from app.services.voice_service import voice_service

logger = logging.getLogger(__name__)


class AIService:

    async def process_request(
        self,
        message: str,
        user_id: str = "anonymous",
        conversation_id: Optional[str] = None,
        language: str = "auto",
        mode: str = "assistant",
        persona: Optional[str] = None,
        user_nickname: str = "बेटा",
        user_gender: str = "female",
        include_audio: bool = False,
        recent_turns: Optional[List[Dict[str, str]]] = None,
        personal_memories: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Full-stack AI request lifecycle:
        1. Context & Tool Enrichment
        2. Persona & Prompt Construction
        3. Ultra-Fast Model Inference
        4. Structured Action Detection
        5. Optional Server-side Audio Synthesis
        """
        logger.info(f"🧠 AIService process: mode={mode}, persona={persona}, user={user_id}, msg='{message[:40]}...'")

        # 1. Build Backend Context & execute live data tools if needed
        context_data = await context_service.build_assistant_context(
            user_id=user_id,
            user_message=message,
            mode=mode,
            conversation_history=recent_turns
        )

        live_data = context_data.get("live_data_context", "")
        detected_action = context_data.get("action_intent")

        # 2. Build Contextual System Prompt based on specialized mode
        if mode in ["fake_call", "call"]:
            valid_mode = "fake_call"
            max_tok = 60
        elif mode in ["voice_assistant", "voice"]:
            valid_mode = "voice_assistant"
            max_tok = 450
        elif mode == "emergency":
            valid_mode = "emergency"
            max_tok = 150
        else:
            valid_mode = "chatbot"
            max_tok = 1500

        system_prompt = voice_assistant_manager.build_prompt(
            user_message=message + live_data,
            mode=valid_mode,
            persona=persona,
            session_context=live_data,
            user_nickname=user_nickname,
            user_gender=user_gender,
            recent_turns=recent_turns or [],
            personal_memories=personal_memories or []
        )

        # 3. Model Inference via AIRouter
        reply_text = await ai_router.route_and_generate(
            prompt=message + (f"\n\nContext: {live_data}" if live_data else ""),
            system_prompt=system_prompt,
            mode=valid_mode,
            history=recent_turns,
            max_tokens=max_tok,
            temperature=0.35 if valid_mode == "chatbot" else 0.25
        )

        # 4. Optional Server-Side TTS Generation
        audio_base64 = ""
        if include_audio and reply_text:
            try:
                voice_type = "female" if (persona or "").lower() in ["mother", "sister", "dost", "friend"] else "male"
                audio_bytes = await voice_service.text_to_speech(
                    text=reply_text,
                    voice_type=voice_type,
                    language=language
                )
                if audio_bytes and len(audio_bytes) > 100:
                    audio_base64 = base64.b64encode(audio_bytes).decode("utf-8")
            except Exception as e:
                logger.warning(f"Server-side TTS generation warning: {e}")

        # 5. Determine Response Type
        response_type = "assistant_action" if detected_action else "assistant_response"

        return {
            "success": True,
            "type": response_type,
            "message": reply_text,
            "language": language,
            "audio_base64": audio_base64,
            "action": detected_action,
            "conversation_id": conversation_id or "default_session"
        }


ai_service = AIService()

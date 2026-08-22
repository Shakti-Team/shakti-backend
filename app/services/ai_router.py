"""
Shakti AI Router
Routes prompts to the best available LLM (Groq LPU or Gemini fallback)
based on task type, required latency, and language.
"""
import logging
import re
from typing import List, Dict, Any, Optional
from app.services.groq_service import groq_service
from app.services.gemini_service import gemini_service

logger = logging.getLogger(__name__)


class AIRouter:
    def __init__(self):
        # Ordered model preference pool for low-latency LPU inference
        self.fast_models = [
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "groq/compound-mini",
            "groq/compound",
        ]

    async def route_and_generate(
        self,
        prompt: str,
        system_prompt: str,
        mode: str = "assistant",
        history: Optional[List[Dict[str, str]]] = None,
        max_tokens: int = 300,
        temperature: float = 0.3
    ) -> str:
        """
        Executes generation using ultra-fast Groq LPU with Gemini resilience fallback.
        """
        # 1. Primary: Ultra-Fast Groq Inference (< 250ms)
        try:
            reply = await groq_service.generate_fast_reply(
                prompt=prompt,
                system_prompt=system_prompt,
                chat_history=history,
                max_tokens=max_tokens,
                temperature=temperature
            )
            if reply and reply.strip():
                clean_reply = self._clean_output(reply, mode=mode)
                if clean_reply:
                    return clean_reply
        except Exception as e:
            logger.warning(f"Groq routing exception in mode {mode}: {e}")

        # 2. Resilient Fallback: Google Gemini API
        try:
            full_prompt = f"{system_prompt}\n\nUser: {prompt}\nAssistant:"
            gemini_reply = await gemini_service.generate_response(
                prompt=full_prompt,
                chat_history=history
            )
            if gemini_reply and gemini_reply.strip():
                return self._clean_output(gemini_reply, mode=mode)
        except Exception as e:
            logger.error(f"Gemini fallback exception in mode {mode}: {e}")

        # 3. Graceful Fallback
        if mode == "fake_call":
            return "हाँ, फोन चालू रखो, मैं सुन रही हूँ।"
        return "मैं आपकी पूरी सहायता करने के लिए तैयार हूँ। बताइए मैं क्या मदद करूँ?"

    def _clean_output(self, text: str, mode: str = "assistant") -> str:
        """Strips reasoning artifacts. Preserves markdown for chatbot, cleans for voice."""
        if not text:
            return ""
        clean = re.sub(r'<think>[\s\S]*?</think>', '', text, flags=re.IGNORECASE)
        clean = re.sub(r'^<think>[\s\S]*$', '', clean, flags=re.IGNORECASE)
        clean = re.sub(r"^\s*Here\s*'?s?\s*a?\s*thinking\s*process:[\s\S]*?\n\n", '', clean, flags=re.IGNORECASE)
        clean = re.sub(r"^\s*\d+\.\s*Analyze\s+User\s+Input:[\s\S]*?\n\n", '', clean, flags=re.IGNORECASE)

        if mode == "chatbot":
            # Keep markdown formatting (bold, bullet points, headers) for rich Chatbot UI
            return clean.strip()

        # Clean markdown symbols for voice assistant and fake calls
        clean = clean.replace('"', '').replace('*', '').replace('#', '').replace('`', '').strip()
        return clean


ai_router = AIRouter()

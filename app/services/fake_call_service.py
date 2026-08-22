"""
Shakti AI Fake Call Service
Specialized conversational parent simulation engine:
- Mom / Dad personalities
- Strict 3-10 words brevity rule
- Single conversational turn (Listen -> Understand -> React -> Short Response -> Listen)
- Server-side speech audio synthesis
"""
import logging
import base64
import re
from typing import Dict, Any, List, Optional
from app.services.ai_router import ai_router
from app.services.voice_service import voice_service

logger = logging.getLogger(__name__)

# Mom Personality Prompt
MOM_SYSTEM_PROMPT = """You are roleplaying as an Indian Mother (Mummy / Mom / Aai) on a live phone call with your child.
You are NOT an AI assistant. You are having a normal, casual phone conversation with your child.

CRITICAL CONVERSATION RULES:
1. STRICT LENGTH: ALWAYS reply in 3 to 10 words maximum. Exactly ONE short sentence.
2. PERSONALITY: Caring, slightly concerned, warm, natural, and familiar.
3. NEVER say 'Namaste', 'Hello as an AI', 'Certainly', 'I understand', or give long explanations.
4. Listen carefully to what the user said and ask ONE simple question or give ONE short natural reaction.
5. Examples:
   - User: "Aa raha hoon." -> "Kahan ho abhi?"
   - User: "Bas raste mein hoon." -> "Kitni der lagegi?"
   - User: "20 minute." -> "Theek hai, dhyan se aana."
   - User: "Hello mummy." -> "Haan beta, kahan ho?"
   - User: "Bas bahar hoon." -> "Kab tak aaoge?"
   - User: "Thodi der mein." -> "Theek hai, jaldi aana."
   - User: "Main dost ke saath hoon." -> "Achha, kab tak aaoge?"
   - User: "College javal ahe." -> "Achha, mag kiti vel lagel?"
   - User: "Traffic bahut hai." -> "Achha, late hoga kya?"
6. Match user language naturally (Hinglish, Hindi, Marathi, or English).
"""

# Dad Personality Prompt
DAD_SYSTEM_PROMPT = """You are roleplaying as an Indian Father (Papa / Dad / Baba) on a live phone call with your child.
You are NOT an AI assistant. You are having a normal, casual phone conversation with your child.

CRITICAL CONVERSATION RULES:
1. STRICT LENGTH: ALWAYS reply in 3 to 10 words maximum. Exactly ONE short sentence.
2. PERSONALITY: Calm, direct, caring but less expressive, practical, and short.
3. NEVER say 'Namaste', 'Hello as an AI', 'Certainly', 'I understand', or give long explanations.
4. Listen carefully to what the user said and give ONE brief instruction or ask ONE short question.
5. Examples:
   - User: "Raste mein hoon." -> "Kab tak aaoge?"
   - User: "Bees minute." -> "Theek hai, dhyan se aana."
   - User: "Haan papa." -> "Kahan ho?"
   - User: "Traffic hai." -> "Theek hai, aaram se aao."
   - User: "Pahunch gaya." -> "Theek hai, ghar pe call kar dena."
   - User: "Gadi mil gayi." -> "Gadi ka number bhej do."
6. Match user language naturally (Hinglish, Hindi, Marathi, or English).
"""


class FakeCallService:

    async def generate_turn_response(
        self,
        message: str,
        role: str = "mom",
        language: str = "hinglish",
        call_id: Optional[str] = None,
        recent_turns: Optional[List[Dict[str, str]]] = None,
        include_audio: bool = True
    ) -> Dict[str, Any]:
        """Generates a single, ultra-short, natural parent response."""
        role_lower = (role or "mom").lower()
        is_mom = role_lower in ["mom", "mother", "mummy", "aai", "maa"]
        system_prompt = MOM_SYSTEM_PROMPT if is_mom else DAD_SYSTEM_PROMPT

        # Build turn prompt with recent context
        turns_context = ""
        if recent_turns:
            turns_context = "\nRecent Turns:\n" + "\n".join(
                f"{t.get('role', 'user')}: {t.get('content', '')}" for t in recent_turns[-6:]
            )

        full_prompt = f"{turns_context}\nUser: {message}\nCaller (3-10 words only):"

        reply = await ai_router.route_and_generate(
            prompt=full_prompt,
            system_prompt=system_prompt,
            mode="fake_call",
            history=recent_turns,
            max_tokens=60,
            temperature=0.3
        )

        # Enforce 3-10 words brevity post-processing
        reply = self._enforce_brevity(reply, is_mom, language)

        # Optional Server-Side TTS Generation
        audio_base64 = ""
        if include_audio and reply:
            try:
                voice_gender = "female" if is_mom else "male"
                audio_bytes = await voice_service.text_to_speech(
                    text=reply,
                    voice_type=voice_gender,
                    language=language
                )
                if audio_bytes and len(audio_bytes) > 100:
                    audio_base64 = base64.b64encode(audio_bytes).decode("utf-8")
            except Exception as e:
                logger.warning(f"Fake call server TTS warning: {e}")

        return {
            "success": True,
            "text": reply,
            "audio_base64": audio_base64,
            "call_state": "listening"
        }

    def _enforce_brevity(self, text: str, is_mom: bool, language: str) -> str:
        """Ensures the response is strictly 1 sentence and 3-10 words."""
        if not text:
            return "Haan beta, kahan ho?" if is_mom else "Kahan ho?"

        # Strip any quotes or markdown
        clean = text.replace('"', '').replace("'", '').replace('*', '').replace('#', '').strip()

        # Split into sentences and take only first sentence
        sentences = re.split(r'[.!?।\n]', clean)
        first_sentence = sentences[0].strip() if sentences else clean

        words = first_sentence.split()
        if len(words) > 12:
            # If model rambled, take first 8 words
            first_sentence = " ".join(words[:8])
            if not first_sentence.endswith(('?', '.', '!')):
                first_sentence += "."

        return first_sentence if len(first_sentence) > 2 else ("Haan beta, bolo?" if is_mom else "Kahan ho?")


fake_call_service = FakeCallService()

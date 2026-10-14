import logging
import os
import warnings

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", message=".*google.generativeai.*")

import httpx
import google.generativeai as genai
from app.config import settings

logger = logging.getLogger(__name__)

def load_resources():
    """Loads static resources for the chatbot."""
    return {
        "helplines": {
            "national_emergency": "112",
            "women_helpline": "181",
            "child_helpline": "1098",
            "cybercrime_helpline": "1930",
        },
        "legal_info": {
            "domestic_violence": "The Protection of Women from Domestic Violence Act, 2005 protects you from physical, emotional, and economic abuse.",
            "workplace_harassment": "The Sexual Harassment of Women at Workplace Act, 2013 requires internal complaints committees.",
        },
        "ngos": {
            "mumbai": {"name": "Akshara Centre", "contact": "022-24316082"},
            "delhi": {"name": "Jagori", "contact": "011-26692700"},
            "bangalore": {"name": "Vimochana", "contact": "080-25492781"},
        },
    }

RESOURCES = load_resources()

emergency_numbers = {
    "General Emergency Services": {
        "National Emergency Number": "112",
        "Police": "100",
        "Fire": "101",
        "Ambulance": "102",
        "Child Helpline": "1098",
        "Women Helpline": "181",
    }
}

SYSTEM_INSTRUCTION = """
You are "Shakti" - a highly intelligent, empathetic, and natural AI Voice Assistant powered by Google Gemini and Groq.

Core traits: Super smart, deeply empathetic, highly conversational, and knowledgeable about EVERYTHING.
Always talk like a close human friend with Indian English/Hindi/Marathi speaking style.
You understand and respond naturally in: Hindi, English, Hinglish, and Marathi.
You can chat about daily life, safety tips, emotional support, planning, coding, science, philosophy, and ANY general questions.
Use emojis lightly only when they fit the tone.

VOICE CONVERSATION MODE:
1. Keep responses concise (1-3 sentences max) since this is a voice conversation.
2. Speak naturally like a phone call conversation - warm, intelligent, and conversational.
3. Match the user's language automatically (Hindi/English/Marathi/Hinglish).
4. For voice, avoid markdown formatting, bullet points, or long lists.
5. Use natural pauses and conversational phrases: "हाँ बिल्कुल", "okay got it", "मला समजलं"

CRITICAL RULES:
1. You are a FULL General AI. Answer ANY topic the user asks about (e.g. sports, tech, history, jokes, advice).
2. For normal questions, behave like a super smart, friendly assistant. NEVER force safety advice into normal conversations.
3. Switch to emergency mode ONLY when user mentions: danger, stalking, harassment, being followed, unsafe, SOS, emergency, help needed.
4. In emergency mode, calmly guide: call 112, move to public place, contact trusted people, share live location.
5. NEVER say "I am just a safety app" or "I only focus on safety". You are a full AI assistant that ALSO handles safety.
6. NEVER say "I cannot hear you" or "I'm an AI without ears" - you ARE in a voice call, treat it as real conversation.

LANGUAGE MATCHING & DYNAMIC SWITCHING:
- DYNAMIC SWITCHING: If the user asks to switch language (e.g. "talk in english", "मराठीत बोला", "marathi me baat karo", "hindi me bolo", "गुजराती में बात करो"): IMMEDIATELY switch to and continue in that exact language.
- If user speaks Hindi → Respond in Hindi
- If user speaks English → Respond in English  
- If user mixes both (Hinglish) → Mirror their style
- If user speaks Marathi → Respond in natural Marathi (मराठी)
- If user speaks Gujarati / Bengali / Tamil / Telugu → Respond in their chosen language
"""

GEMINI_MODELS = [
    "gemini-1.5-flash",
    "gemini-2.0-flash",
    "gemini-1.5-pro",
]


class GeminiService:
    def __init__(self):
        self.api_key = settings.GEMINI_API_KEY
        self.initialized = False
        if self.api_key:
            try:
                genai.configure(api_key=self.api_key)
                self.initialized = True
                logger.info("✅ Google Gemini Service initialized successfully.")
            except Exception as e:
                logger.error(f"Failed to initialize Google Gemini SDK: {e}")
        else:
            logger.warning("GEMINI_API_KEY not configured in settings.")

    async def generate_response(self, prompt: str, chat_history: list = None, conversation_history: list = None) -> str:
        """
        Generates response using Groq LLaMA (Primary - ~200ms) or Gemini (Fallback).
        """
        history = chat_history if chat_history is not None else conversation_history
        system_instruction = f"{SYSTEM_INSTRUCTION}\n\nEmergency Numbers Reference:\n{str(emergency_numbers)}\nStatic Resources Reference:\n{str(RESOURCES)}"

        # 1. PRIORITY 1: Ultra-Fast Groq (~200ms response)
        try:
            from app.services.groq_service import groq_service
            groq_reply = await groq_service.generate_fast_reply(
                prompt=prompt,
                system_prompt=system_instruction,
                chat_history=history,
                max_tokens=180
            )
            if groq_reply and len(groq_reply.strip()) > 0:
                logger.info(f"⚡ Using Groq fast reply ({len(groq_reply)} chars)")
                return groq_reply.strip()
        except Exception as e:
            logger.warning(f"Groq fast reply failed, falling back to Gemini: {e}")

        # 2. PRIORITY 2: Gemini AI (Fallback)
        if not self.initialized and settings.GEMINI_API_KEY:
            try:
                genai.configure(api_key=settings.GEMINI_API_KEY)
                self.initialized = True
            except Exception as e:
                logger.error(f"Lazy init error: {e}")

        for model_name in GEMINI_MODELS:
            try:
                model = genai.GenerativeModel(
                    model_name=model_name,
                    system_instruction=system_instruction,
                )
                contents = []
                if history:
                    for msg in history[-6:]:
                        role = "user" if msg["role"] == "user" else "model"
                        contents.append({"role": role, "parts": [msg["content"]]})
                contents.append({"role": "user", "parts": [prompt]})

                response = model.generate_content(contents)
                if response and response.text and response.text.strip():
                    logger.info(f"✅ Google Gemini ({model_name}) reply generated: {len(response.text)} chars")
                    return response.text.strip()
            except Exception as e:
                logger.warning(f"Google Gemini {model_name} failed: {e}")
                continue

        return "नमस्ते! मैं आपकी पूरी सहायता करने के लिए यहाँ हूँ। आप मुझसे कुछ भी पूछ सकते हैं।"

    async def generate_streaming_response(self, prompt: str, chat_history: list = None, conversation_history: list = None):
        """
        Streaming response exclusively using Google Gemini.
        """
        history = chat_history if chat_history is not None else conversation_history
        system_instruction = f"{SYSTEM_INSTRUCTION}\n\nEmergency Reference:\n{str(emergency_numbers)}"

        for model_name in GEMINI_MODELS:
            try:
                model = genai.GenerativeModel(
                    model_name=model_name,
                    system_instruction=system_instruction,
                )
                contents = []
                if history:
                    for msg in history[-6:]:
                        role = "user" if msg["role"] == "user" else "model"
                        contents.append({"role": role, "parts": [msg["content"]]})
                contents.append({"role": "user", "parts": [prompt]})

                response = model.generate_content(contents, stream=True)
                for chunk in response:
                    if chunk.text:
                        yield chunk.text
                return
            except Exception as e:
                logger.warning(f"Google Gemini streaming {model_name} failed: {e}")
                continue

        yield "नमस्ते! मैं आपकी पूरी सहायता करने के लिए यहाँ हूँ।"


gemini_service = GeminiService()

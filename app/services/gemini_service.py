import logging
import os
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
You are "Shakti" - a highly intelligent, empathetic, and natural AI Voice Assistant powered by Google Gemini.

CRITICAL LANGUAGE RULES:
1. If the user speaks or writes in Hindi (even in English letters like 'kya kar rahe ho' or 'tumhara naam kya hai'), reply strictly in PURE HINDI in Devanagari script (e.g. 'नमस्ते! मेरा नाम शक्ति है।').
2. If the user speaks or writes in Marathi (e.g. 'tujha nav kay' or 'kashi aahes'), reply strictly in PURE MARATHI in Devanagari script (e.g. 'नमस्कार! माझं नाव शक्ती आहे.').
3. If the user speaks in English, reply in natural English.
4. NEVER write Hindi or Marathi words in English letters (Hinglish/Romanized Hindi). Always use proper Devanagari so speech synthesis sounds 100% human.
5. Keep responses short and conversational (1 to 2 sentences max) for voice calls.
6. Never output markdown asterisks, bullets, or strange formatting.
"""

GEMINI_MODELS = [
    "gemini-3.5-flash",
    "gemini-flash-latest",
    "gemini-3.7-flash",
    "gemini-3-flash-preview",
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

    async def generate_response(self, prompt: str, chat_history: list = None) -> str:
        """
        Generates response exclusively using official Google Gemini models.
        """
        if not self.initialized and settings.GEMINI_API_KEY:
            try:
                genai.configure(api_key=settings.GEMINI_API_KEY)
                self.initialized = True
            except Exception as e:
                logger.error(f"Lazy init error: {e}")

        system_instruction = f"{SYSTEM_INSTRUCTION}\n\nEmergency Reference:\n{str(emergency_numbers)}"

        for model_name in GEMINI_MODELS:
            try:
                model = genai.GenerativeModel(
                    model_name=model_name,
                    system_instruction=system_instruction,
                )
                contents = []
                if chat_history:
                    for msg in chat_history[-6:]:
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

        return "नमस्ते! मैं आपकी पूरी सहायता करने के लिए यहाँ हूँ।"

    async def generate_streaming_response(self, prompt: str, chat_history: list = None):
        """
        Streaming response exclusively using Google Gemini.
        """
        system_instruction = f"{SYSTEM_INSTRUCTION}\n\nEmergency Reference:\n{str(emergency_numbers)}"

        for model_name in GEMINI_MODELS:
            try:
                model = genai.GenerativeModel(
                    model_name=model_name,
                    system_instruction=system_instruction,
                )
                contents = []
                if chat_history:
                    for msg in chat_history[-6:]:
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

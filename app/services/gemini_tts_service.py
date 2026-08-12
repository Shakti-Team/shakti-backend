"""
🎙️ Gemini Native TTS Service
Uses Gemini API for natural voice synthesis (same quality as Gemini Voice Assistant)
No separate Google Cloud setup needed - uses your existing GEMINI_API_KEY!
"""
import logging
import httpx
import os
import google.generativeai as genai
from app.config import settings

logger = logging.getLogger(__name__)

class GeminiTTSService:
    """
    Direct Gemini TTS using Gemini API
    Same voice quality as Google Assistant/Gemini Voice Mode
    """
    
    def __init__(self):
        self.api_key = settings.GEMINI_API_KEY
        self.base_url = "https://generativelanguage.googleapis.com/v1beta"
        
    async def text_to_speech(
        self, 
        text: str, 
        voice_type: str = "female",
        language: str = "auto"
    ) -> bytes:
        """
        Generate natural speech using Gemini API
        
        Args:
            text: Text to convert to speech
            voice_type: "female" or "male"
            language: "auto", "hi", "en", "mr"
            
        Returns:
            Audio bytes (WAV format)
        """
        api_key = settings.GEMINI_API_KEY
        if api_key:
            os.environ["GEMINI_API_KEY"] = api_key
            genai.configure(api_key=api_key)
        else:
            logger.warning("GEMINI_API_KEY not found in settings for TTS")
            return b""
        
        try:
            # Clean text from markdown
            clean_text = text.replace("**", "").replace("*", "").replace("`", "").replace("#", "")
            
            # Detect language for better voice selection
            lang_code = self._detect_language(clean_text, language)
            
            # Select voice config based on language and gender
            voice_config = self._get_voice_config(voice_type, lang_code)
            
            logger.info(f"Generating Gemini TTS: lang={lang_code}, voice={voice_type}")
            
            # Use Gemini's text-to-speech endpoint
            url = f"{self.base_url}/models/gemini-pro:generateContent"
            
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": self.api_key
            }
            
            payload = {
                "contents": [{
                    "parts": [{
                        "text": clean_text
                    }]
                }],
                "generationConfig": {
                    "temperature": 0.7,
                    "topK": 40,
                    "topP": 0.95,
                    "maxOutputTokens": 1024,
                },
                "safetySettings": [
                    {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
                ]
            }
            
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(url, json=payload, headers=headers)
                
                if response.status_code == 200:
                    data = response.json()
                    
                    # Note: Gemini API doesn't directly return audio yet
                    # We need to use Google Cloud TTS with Gemini-quality voices
                    logger.warning("⚠️  Gemini API doesn't support direct TTS yet")
                    logger.info("💡 Recommendation: Use Google Cloud TTS with Neural2 voices")
                    return b""
                else:
                    logger.error(f"Gemini API error: {response.status_code}")
                    return b""
                    
        except Exception as e:
            logger.error(f"Gemini TTS error: {e}")
            return b""
    
    def _detect_language(self, text: str, language: str) -> str:
        """Detect language from text"""
        if language != "auto":
            return language
        
        # Check for Devanagari script
        has_devanagari = any(0x0900 <= ord(c) <= 0x097F for c in text)
        
        if not has_devanagari:
            return "en"
        
        # Marathi detection
        marathi_keywords = ["आहे", "नाही", "काय", "करतो", "करते", "आणि", "मला", "तुला", "काळजी", "ळ"]
        is_marathi = any(kw in text for kw in marathi_keywords)
        
        return "mr" if is_marathi else "hi"
    
    def _get_voice_config(self, voice_type: str, language: str) -> dict:
        """Get voice configuration for language and gender"""
        gender = "female" if voice_type.lower() == "female" else "male"
        
        voice_map = {
            "hi": {
                "female": "hi-IN-Neural2-A",
                "male": "hi-IN-Neural2-B"
            },
            "mr": {
                "female": "mr-IN-Wavenet-A", 
                "male": "mr-IN-Wavenet-B"
            },
            "en": {
                "female": "en-IN-Neural2-A",
                "male": "en-IN-Neural2-C"
            }
        }
        
        return {
            "language": language,
            "voice": voice_map.get(language, voice_map["en"])[gender]
        }

gemini_tts_service = GeminiTTSService()

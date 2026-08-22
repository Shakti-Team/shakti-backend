"""
Speech-to-Text Service using Groq Whisper API
Supports Hindi, Marathi, English, and Hinglish
"""
import logging
import httpx
import base64
from typing import Optional, Tuple
from app.config import settings

logger = logging.getLogger(__name__)

class SpeechService:
    def __init__(self):
        self.groq_api_key = settings.GROQ_API_KEY
        self.groq_stt_model = settings.GROQ_STT_MODEL
        self.base_url = "https://api.groq.com/openai/v1/audio/transcriptions"
        
    async def transcribe_audio_chunk(
        self, 
        audio_data: bytes, 
        language: str = "auto"
    ) -> dict:
        """Helper for streaming audio chunks."""
        text, lang = await self.transcribe_audio(audio_data, language)
        return {"text": text, "language": lang or "auto"}

    async def transcribe_audio(
        self, 
        audio_data: bytes, 
        language: str = "auto"
    ) -> Tuple[str, Optional[str]]:
        """
        Transcribe audio to text using Groq Whisper API
        
        Args:
            audio_data: Raw audio bytes (WAV format preferred)
            language: Language hint - "auto", "en", "hi", "mr"
            
        Returns:
            Tuple of (transcribed_text, detected_language)
        """
        if not self.groq_api_key:
            logger.error("GROQ_API_KEY not configured for speech-to-text")
            return "", None
            
        if not audio_data or len(audio_data) == 0:
            logger.warning("Empty audio data received")
            return "", None
            
        try:
            # Prepare multipart form data
            files = {
                'file': ('audio.wav', audio_data, 'audio/wav')
            }
            
            data = {
                'model': self.groq_stt_model,
                'response_format': 'verbose_json',  # Get language detection
                'temperature': 0.0  # Deterministic output
            }
            
            # Add language hint if not auto
            if language != "auto":
                language_map = {
                    "en": "en",
                    "hi": "hi",
                    "mr": "mr",
                    "hinglish": "en"  # Treat Hinglish as English variant
                }
                data['language'] = language_map.get(language, "en")
            
            headers = {
                'Authorization': f'Bearer {self.groq_api_key}'
            }
            
            async with httpx.AsyncClient(timeout=30.0) as client:
                logger.info(f"Transcribing audio with Groq Whisper ({len(audio_data)} bytes)")
                response = await client.post(
                    self.base_url,
                    files=files,
                    data=data,
                    headers=headers
                )
                
                if response.status_code == 200:
                    result = response.json()
                    transcribed_text = result.get('text', '').strip()
                    detected_language = result.get('language', None)
                    
                    logger.info(
                        f"Transcription successful: '{transcribed_text[:50]}...' "
                        f"(language: {detected_language})"
                    )
                    
                    return transcribed_text, detected_language
                else:
                    logger.error(
                        f"Groq STT API error ({response.status_code}): {response.text[:200]}"
                    )
                    return "", None
                    
        except Exception as e:
            logger.error(f"Speech transcription failed: {e}")
            return "", None
    
    async def detect_language(self, text: str) -> str:
        """
        Detect language from text content
        Returns: "en", "hi", "mr", or "hinglish"
        """
        if not text:
            return "en"
            
        # Check for Devanagari script (Hindi/Marathi)
        has_devanagari = any(0x0900 <= ord(c) <= 0x097F for c in text)
        
        if not has_devanagari:
            return "en"
        
        # Marathi-specific detection
        marathi_keywords = [
            "आहे", "नाही", "काय", "करतो", "करते", "आणि", 
            "मला", "तुला", "काळजी", "सोबत", "ठीक", "तुझ्या", "ळ"
        ]
        
        is_marathi = any(keyword in text for keyword in marathi_keywords)
        
        if is_marathi:
            return "mr"
        
        # Check for Hinglish (mix of English and Hindi)
        has_english = any(c.isascii() and c.isalpha() for c in text)
        if has_devanagari and has_english:
            return "hinglish"
            
        return "hi"
    
    def detect_threat_keywords(self, text: str) -> Tuple[bool, list, float]:
        """
        Detect threat keywords in transcribed text
        
        Returns:
            Tuple of (is_threat, matched_keywords, confidence)
        """
        threat_keywords = settings.THREAT_KEYWORDS.split(',')
        text_lower = text.lower()
        
        matched = []
        for keyword in threat_keywords:
            keyword = keyword.strip().lower()
            if keyword in text_lower:
                matched.append(keyword)
        
        if not matched:
            return False, [], 0.0
        
        # Calculate confidence based on number of matches and context
        base_confidence = min(len(matched) * 0.3, 1.0)
        
        # Boost confidence for critical keywords
        critical_keywords = ["kill", "murder", "attack", "danger", "help", "bachao", "emergency"]
        has_critical = any(kw in matched for kw in critical_keywords)
        
        confidence = base_confidence + (0.3 if has_critical else 0)
        confidence = min(confidence, 1.0)
        
        return True, matched, confidence

speech_service = SpeechService()

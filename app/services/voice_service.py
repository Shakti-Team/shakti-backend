import logging
import base64
import httpx
from app.config import settings

# Attempt to import edge-tts for free premium neural voices
try:
    import edge_tts
    EDGE_TTS_AVAILABLE = True
except ImportError:
    EDGE_TTS_AVAILABLE = False

logger = logging.getLogger(__name__)

# Default ElevenLabs high-quality voices
ELEVENLABS_VOICES = {
    "female": "21m00Tcm4TlvDq8ikWAM",  # Rachel
    "male": "TxGEqn7nUaPPbx7519Jg"      # Josh
}

# Free Premium Microsoft Azure Neural Indian voices
EDGE_TTS_VOICES = {
    "female": "en-IN-NeerjaNeural",  # High-quality Indian Female Voice (English/Hinglish)
    "male": "en-IN-PrabhatNeural",    # High-quality Indian Male Voice (English/Hinglish)
    "hindi_female": "hi-IN-SwaraNeural",  # High-quality Hindi Female Voice
    "hindi_male": "hi-IN-MadhurNeural",    # High-quality Hindi Male Voice
    "marathi_female": "mr-IN-AarohiNeural",  # High-quality Marathi Female Voice
    "marathi_male": "mr-IN-ManoharNeural"    # High-quality Marathi Male Voice
}

class VoiceService:
    def __init__(self):
        self.groq_api_key = settings.GROQ_API_KEY
        self.groq_tts_model = settings.GROQ_TTS_MODEL
        self.groq_voice_female = settings.GROQ_TTS_VOICE_FEMALE
        self.groq_voice_male = settings.GROQ_TTS_VOICE_MALE
        self.elevenlabs_api_key = settings.ELEVENLABS_API_KEY
        self.base_url = "https://api.elevenlabs.io/v1"

    async def _generate_groq_tts(self, text: str, voice_type: str) -> bytes:
        """
        Generates voice audio using Groq's OpenAI-compatible TTS endpoint.
        """
        if not self.groq_api_key:
            return b""

        voice = (
            self.groq_voice_male
            if voice_type.lower() == "male"
            else self.groq_voice_female
        )
        clean_text = text.replace("**", "").replace("*", "").replace("`", "").replace("#", "")
        url = "https://api.groq.com/openai/v1/audio/speech"
        headers = {
            "Authorization": f"Bearer {self.groq_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.groq_tts_model,
            "voice": voice,
            "input": clean_text[:3900],
            "response_format": "wav",
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                logger.info(f"Attempting Groq TTS with voice: {voice}")
                response = await client.post(url, json=payload, headers=headers)
                if response.status_code == 200:
                    logger.info("Groq TTS audio generation successful.")
                    return response.content
                logger.warning(
                    "Groq TTS failed (%s): %s",
                    response.status_code,
                    response.text[:240],
                )
        except Exception as e:
            logger.warning(f"Failed to call Groq TTS API: {e}")

        return b""

    def _detect_edge_voice(self, text: str, voice_type: str = "female") -> str:
        gender = "male" if voice_type.lower() == "male" else "female"
        
        # Check for Devanagari Unicode characters (Hindi & Marathi write in Devanagari)
        has_devanagari = any(ord(c) >= 0x0900 and ord(c) <= 0x097F for c in text)
        if not has_devanagari:
            return EDGE_TTS_VOICES[gender]
            
        # Check if text contains Marathi-specific character ळ (0x0933)
        # or common Marathi grammatical words: आहे, नाही, काय, करतो, करते, आणि, पण, मला, तुला, आम्ही, काळजी
        marathi_keywords = ["आहे", "नाही", "काय", "करतो", "करते", "आणि", "मला", "तुला", "काळजी", "सोबत", "ठीक", "तुझ्या"]
        is_marathi = "ळ" in text or any(word in text for word in marathi_keywords)
        
        if is_marathi:
            return EDGE_TTS_VOICES[f"marathi_{gender}"]
        else:
            return EDGE_TTS_VOICES[f"hindi_{gender}"]

    async def _generate_edge_tts(self, text: str, voice_type: str) -> bytes:
        """
        Generates premium free neural voice audio bytes using Microsoft Edge TTS (Indian accent).
        Automatically detects language (English/Hinglish, Hindi, Marathi) for the speaker.
        """
        if not EDGE_TTS_AVAILABLE:
            logger.error("edge-tts library is not installed.")
            return b""

        voice = self._detect_edge_voice(text, voice_type)
        clean_text = text.replace("**", "").replace("*", "").replace("`", "").replace("#", "")

        try:
            logger.info(f"Generating free neural voice using edge-tts: {voice}")
            communicate = edge_tts.Communicate(clean_text, voice)
            audio_bytes = b""
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio_bytes += chunk["data"]
            return audio_bytes
        except Exception as e:
            logger.error(f"Failed to generate speech using edge-tts: {e}")
            return b""

    async def text_to_speech(self, text: str, voice_type: str = "female") -> bytes:
        """
        Synthesizes text into high-quality speech audio.
        1. Tries Groq TTS if GROQ_API_KEY is configured.
        2. Tries ElevenLabs if API key is provided and valid.
        3. Automatically falls back to Microsoft Edge Neural TTS (Indian English accent).
        """
        groq_audio = await self._generate_groq_tts(text, voice_type)
        if groq_audio:
            return groq_audio

        has_elevenlabs_key = bool(self.elevenlabs_api_key and "your_elevenlabs_api_key" not in self.elevenlabs_api_key)
        
        # If ElevenLabs API Key is present, attempt to use it
        if has_elevenlabs_key:
            voice_id = ELEVENLABS_VOICES.get(voice_type.lower(), ELEVENLABS_VOICES["female"])
            clean_text = text.replace("**", "").replace("*", "").replace("`", "").replace("#", "")
            url = f"{self.base_url}/text-to-speech/{voice_id}"
            headers = {
                "xi-api-key": self.elevenlabs_api_key,
                "Content-Type": "application/json"
            }
            data = {
                "text": clean_text,
                "model_id": "eleven_multilingual_v2",
                "voice_settings": {
                    "stability": 0.5,
                    "similarity_boost": 0.75
                }
            }

            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    logger.info(f"Attempting ElevenLabs TTS for voice: {voice_id}")
                    response = await client.post(url, json=data, headers=headers)
                    if response.status_code == 200:
                        logger.info("ElevenLabs audio generation successful.")
                        return response.content
                    else:
                        logger.warning(f"ElevenLabs failed ({response.status_code}). Falling back to free Edge-TTS.")
            except Exception as e:
                logger.warning(f"Failed to call ElevenLabs API: {e}. Falling back to free Edge-TTS.")

        # Fallback to 100% free Microsoft Edge Neural TTS (with premium Indian accent)
        if EDGE_TTS_AVAILABLE:
            audio_bytes = await self._generate_edge_tts(text, voice_type)
            if audio_bytes:
                return audio_bytes

        # Absolute fallback: return empty bytes
        logger.error("All speech synthesis services failed.")
        return b""

voice_service = VoiceService()

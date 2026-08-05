import logging
import base64
import os
import httpx
from app.config import settings

# Attempt to import edge-tts for free premium neural voices
try:
    import edge_tts
    EDGE_TTS_AVAILABLE = True
except ImportError:
    EDGE_TTS_AVAILABLE = False

# Optional Google Cloud Speech synthesis
try:
    from google.cloud import texttospeech
    GOOGLE_TTS_AVAILABLE = True
except ImportError:
    GOOGLE_TTS_AVAILABLE = False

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

    async def _generate_google_tts(self, text: str, voice_type: str, language: str = "auto") -> bytes:
        """Generate speech with Google Cloud Text-to-Speech for clearer Hindi/Marathi output."""
        if not GOOGLE_TTS_AVAILABLE:
            logger.warning("google-cloud-texttospeech is not installed")
            return b""

        if not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
            logger.warning("GOOGLE_APPLICATION_CREDENTIALS is not set")
            return b""

        try:
            client = texttospeech.TextToSpeechClient()
            input_text = texttospeech.SynthesisInput(text=text)

            language_code = settings.GOOGLE_TTS_LANGUAGE
            if language == "auto":
                lang = "hi-IN" if any(ord(c) >= 0x0900 and ord(c) <= 0x097F for c in text) else "en-IN"
            else:
                lang = language

            voice_name = "hi-IN-SwaraNeural"
            if "mr" in lang.lower() or "marathi" in text.lower():
                voice_name = "mr-IN-AarohiNeural"
            elif "hi" in lang.lower() or "hindi" in text.lower():
                voice_name = "hi-IN-SwaraNeural"
            else:
                voice_name = "en-IN-NeerjaNeural"

            voice = texttospeech.VoiceSelectionParams(
                language_code=lang,
                name=voice_name,
            )
            audio_config = texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.LINEAR16,
            )
            response = client.synthesize_speech(
                request={"input": input_text, "voice": voice, "audio_config": audio_config}
            )
            return response.audio_content
        except Exception as e:
            logger.warning(f"Google TTS failed: {e}")
            return b""

    async def text_to_speech(self, text: str, voice_type: str = "female", language: str = "auto") -> bytes:
        """
        Synthesizes text into high-quality speech audio with best Indian language support.
        Priority: Google Cloud TTS (best for natural Hindi/Marathi) > Edge TTS > Groq TTS > ElevenLabs
        """

        # PRIORITY 1: Google Cloud TTS - Best for Hindi/Marathi naturalness
        if GOOGLE_TTS_AVAILABLE and os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
            logger.info("Trying Google Cloud TTS")
            google_audio = await self._generate_google_tts(text, voice_type, language)
            if google_audio and len(google_audio) > 1000:
                logger.info(f"Google TTS success: {len(google_audio)} bytes")
                return google_audio
            logger.warning("Google TTS failed or returned empty audio")

        # PRIORITY 2: Microsoft Edge TTS - FREE and good for Indian languages
        if EDGE_TTS_AVAILABLE:
            logger.info("Using Edge TTS (best for Indian languages)")
            audio_bytes = await self._generate_edge_tts(text, voice_type)
            if audio_bytes and len(audio_bytes) > 1000:  # Verify audio is valid
                logger.info(f"Edge TTS success: {len(audio_bytes)} bytes")
                return audio_bytes
            logger.warning("Edge TTS returned empty/invalid audio")
        else:
            logger.warning("edge-tts not installed. Install: pip install edge-tts")
        
        # PRIORITY 3: Groq TTS - Fast but English-only
        if self.groq_api_key:
            logger.info("Trying Groq TTS as fallback")
            groq_audio = await self._generate_groq_tts(text, voice_type)
            if groq_audio and len(groq_audio) > 1000:
                logger.info(f"Groq TTS success: {len(groq_audio)} bytes")
                return groq_audio
            logger.warning("Groq TTS failed or returned empty audio")
        
        # PRIORITY 4: ElevenLabs - Premium (if key provided)
        has_elevenlabs_key = bool(
            self.elevenlabs_api_key and 
            "your_elevenlabs_api_key" not in self.elevenlabs_api_key and
            len(self.elevenlabs_api_key) > 20
        )
        
        if has_elevenlabs_key:
            logger.info("Trying ElevenLabs TTS as last resort")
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
                    response = await client.post(url, json=data, headers=headers)
                    if response.status_code == 200:
                        logger.info(f"ElevenLabs TTS success: {len(response.content)} bytes")
                        return response.content
                    else:
                        logger.warning(f"ElevenLabs failed: {response.status_code}")
            except Exception as e:
                logger.error(f"ElevenLabs API error: {e}")

        # All methods failed
        logger.error("❌ ALL TTS services failed. No audio generated.")
        return b""

voice_service = VoiceService()

import logging
import base64
import os
import httpx
from app.config import settings

# Optional Google Cloud Speech synthesis
try:
    from google.cloud import texttospeech
    GOOGLE_TTS_AVAILABLE = True
except ImportError:
    GOOGLE_TTS_AVAILABLE = False

logger = logging.getLogger(__name__)

# Default ElevenLabs high-quality voices fallback
ELEVENLABS_VOICES = {
    "female": "21m00Tcm4TlvDq8ikWAM",  # Rachel
    "male": "TxGEqn7nUaPPbx7519Jg"      # Josh
}


class VoiceService:
    def __init__(self):
        self.elevenlabs_api_key = settings.ELEVENLABS_API_KEY
        self.base_url = "https://api.elevenlabs.io/v1"
        self._ensure_google_credentials()

    def _ensure_google_credentials(self):
        """Ensures GOOGLE_APPLICATION_CREDENTIALS environment variable points to a valid file."""
        current_cred = os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or getattr(settings, "GOOGLE_APPLICATION_CREDENTIALS", "")
        
        # Check if already a valid file
        if current_cred and os.path.isfile(current_cred):
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = os.path.abspath(current_cred)
            return

        # Look in backend root directory and Demo Test directory
        backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        possible_paths = [
            os.path.join(backend_dir, "credentials.json"),
            os.path.join(backend_dir, "my-key.json"),
            os.path.join(os.path.dirname(backend_dir), "Demo Test", "credentials.json"),
        ]
        
        for path in possible_paths:
            if os.path.isfile(path):
                os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = path
                logger.info(f"Google Cloud credentials loaded from: {path}")
                return

    async def _generate_google_tts(self, text: str, voice_type: str, language: str = "auto") -> bytes:
        """
        Generate natural speech with Google Cloud Text-to-Speech WaveNet voices.
        Supports Hindi, Marathi, and English (India).
        """
        if not GOOGLE_TTS_AVAILABLE:
            logger.warning("google-cloud-texttospeech is not installed")
            return b""

        self._ensure_google_credentials()

        if not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
            logger.warning("GOOGLE_APPLICATION_CREDENTIALS is not set or file not found")
            return b""

        try:
            client = texttospeech.TextToSpeechClient()
<<<<<<< Updated upstream
            
            # Clean text from markdown
            clean_text = text.replace("**", "").replace("*", "").replace("`", "").replace("#", "")
            input_text = texttospeech.SynthesisInput(text=clean_text)

            # Auto-detect language from text
            has_devanagari = any(ord(c) >= 0x0900 and ord(c) <= 0x097F for c in text)
            
            # Marathi detection
            marathi_keywords = ["आहे", "नाही", "काय", "करतो", "करते", "आणि", "मला", "तुला", "काळजी", "सोबत", "ळ"]
            is_marathi = has_devanagari and any(kw in text for kw in marathi_keywords)
            
            # Select language and BEST QUALITY Neural2/Journey/Studio voices
=======

            # Clean text from markdown and asterisks
            clean_text = (
                text.replace("**", "")
                .replace("*", "")
                .replace("`", "")
                .replace("#", "")
                .replace("~", "")
                .strip()
            )
            if not clean_text:
                return b""

            input_text = texttospeech.SynthesisInput(text=clean_text)

            # Auto-detect language from text
            has_devanagari = any(0x0900 <= ord(c) <= 0x097F for c in clean_text)

            # Marathi detection
            marathi_keywords = ["आहे", "नाही", "काय", "करतो", "करते", "आणि", "मला", "तुला", "काळजी", "सोबत", "ळ", "कसा", "कशी", "घरी"]
            is_marathi = has_devanagari and any(kw in clean_text for kw in marathi_keywords)

>>>>>>> Stashed changes
            gender = "FEMALE" if voice_type.lower() == "female" else "MALE"
            
            if is_marathi:
                lang = "mr-IN"
                voice_name = "mr-IN-Wavenet-A" if gender == "FEMALE" else "mr-IN-Wavenet-B"
                logger.info(f"🎙️ Using Marathi WaveNet voice: {voice_name}")
            elif has_devanagari:
                lang = "hi-IN"
                voice_name = "hi-IN-Wavenet-A" if gender == "FEMALE" else "hi-IN-Wavenet-B"
                logger.info(f"🎙️ Using Hindi WaveNet voice: {voice_name}")
            else:
                lang = "en-IN"
                voice_name = "en-IN-Wavenet-A" if gender == "FEMALE" else "en-IN-Wavenet-B"
                logger.info(f"🎙️ Using English-IN WaveNet voice: {voice_name}")

            voice = texttospeech.VoiceSelectionParams(
                language_code=lang,
                name=voice_name,
            )
<<<<<<< Updated upstream
            
            # Premium audio config for natural sound (Gemini-like quality)
=======

            # Premium MP3 audio config
>>>>>>> Stashed changes
            audio_config = texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.MP3,
                speaking_rate=1.0,
                pitch=0.0,
            )
            
            response = client.synthesize_speech(
                request={"input": input_text, "voice": voice, "audio_config": audio_config}
            )
<<<<<<< Updated upstream
            
            if response.audio_content and len(response.audio_content) > 1000:
                logger.info(f"✅ Google Neural2 TTS success: {len(response.audio_content)} bytes")
=======

            if response.audio_content and len(response.audio_content) > 100:
                logger.info(f"✅ Google Cloud WaveNet TTS success: {len(response.audio_content)} bytes")
>>>>>>> Stashed changes
                return response.audio_content
            else:
                logger.warning("Google TTS returned empty audio")
                return b""
                
        except Exception as e:
            logger.error(f"Google TTS failed: {e}")
            return b""

    async def text_to_speech(self, text: str, voice_type: str = "female", language: str = "auto") -> bytes:
        """
        Synthesizes text into high-quality speech audio with best Indian language support.
        Priority: Google Cloud TTS (WaveNet) > ElevenLabs (Fallback)
        """
        # PRIORITY 1: Google Cloud TTS - Best for Hindi/Marathi/English naturalness
        if GOOGLE_TTS_AVAILABLE:
            google_audio = await self._generate_google_tts(text, voice_type, language)
            if google_audio and len(google_audio) > 100:
                return google_audio
<<<<<<< Updated upstream
            logger.warning("Google TTS failed or returned empty audio")
        
        # PRIORITY 4: ElevenLabs - Premium (if key provided)
=======

        # PRIORITY 2: ElevenLabs - Fallback (if key configured)
>>>>>>> Stashed changes
        has_elevenlabs_key = bool(
            self.elevenlabs_api_key and 
            "your_elevenlabs_api_key" not in self.elevenlabs_api_key and
            len(self.elevenlabs_api_key) > 20
        )
        
        if has_elevenlabs_key:
            logger.info("Trying ElevenLabs TTS fallback")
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
                async with httpx.AsyncClient(timeout=10.0) as client:
                    response = await client.post(url, json=data, headers=headers)
                    if response.status_code == 200:
                        logger.info(f"ElevenLabs TTS success: {len(response.content)} bytes")
                        return response.content
            except Exception as e:
                logger.error(f"ElevenLabs API error: {e}")

        logger.error("❌ All backend TTS services failed.")
        return b""

voice_service = VoiceService()

import logging
import base64
import os
import re
from app.config import settings

# Google Cloud Speech synthesis
try:
    from google.cloud import texttospeech
    GOOGLE_TTS_AVAILABLE = True
except ImportError:
    GOOGLE_TTS_AVAILABLE = False

logger = logging.getLogger(__name__)


class VoiceService:
    def __init__(self):
        self.creds_path = self._find_credentials_path()

    def _find_credentials_path(self) -> str | None:
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        possible_paths = [
            os.getenv("GOOGLE_APPLICATION_CREDENTIALS"),
            os.path.join(base_dir, "credentials", "google-tts-key.json"),
            os.path.join(os.getcwd(), "credentials", "google-tts-key.json"),
            "credentials/google-tts-key.json",
        ]
        for path in possible_paths:
            if path and os.path.exists(path):
                logger.info(f"Loaded Google Cloud TTS credentials from: {path}")
                return os.path.abspath(path)
        return None
    def _clean_text(self, text: str) -> str:
        """Clean text from markdown, emojis, and unsupported unicode characters."""
        clean_text = re.sub(r'[*_`#~\[\]\(\)>]', '', text)
        clean_text = re.sub(r'[\U00010000-\U0010ffff]', '', clean_text)
        clean_text = re.sub(r'[\u2600-\u27bf]', '', clean_text)
        clean_text = re.sub(r'[\u2300-\u23ff]', '', clean_text)
        clean_text = re.sub(r'[\u2b50-\u2b55]', '', clean_text)
        return re.sub(r'\s+', ' ', clean_text).strip()

    async def _generate_google_tts(self, text: str, voice_type: str = "female", language: str = "auto") -> bytes:
        """
        Generate speech with Google Cloud Text-to-Speech Neural2 Indian voices.
        """
        if not GOOGLE_TTS_AVAILABLE:
            logger.warning("google-cloud-texttospeech is not installed")
            return b""

        try:
            clean_text = self._clean_text(text)
            if not clean_text:
                return b""

            if self.creds_path:
                client = texttospeech.TextToSpeechClient.from_service_account_file(self.creds_path)
            else:
                client = texttospeech.TextToSpeechClient()
            input_text = texttospeech.SynthesisInput(text=clean_text)

            # Auto-detect language from text
            has_devanagari = any(ord(c) >= 0x0900 and ord(c) <= 0x097F for c in clean_text)
            
            # Marathi detection
            marathi_keywords = ["आहे", "नाही", "काय", "करतो", "करते", "आणि", "मला", "तुला", "काळजी", "सोबत", "ळ"]
            is_marathi = has_devanagari and any(kw in clean_text for kw in marathi_keywords)
            
            gender = "FEMALE" if voice_type.lower() == "female" else "MALE"
            
            if is_marathi:
                lang = "mr-IN"
                voice_name = "mr-IN-Wavenet-A" if gender == "FEMALE" else "mr-IN-Wavenet-B"
            elif has_devanagari:
                lang = "hi-IN"
                voice_name = "hi-IN-Chirp3-HD-Aoede" if gender == "FEMALE" else "hi-IN-Chirp3-HD-Fenrir"
            else:
                lang = "en-IN"
                voice_name = "en-IN-Chirp3-HD-Aoede" if gender == "FEMALE" else "en-IN-Chirp3-HD-Fenrir"

            try:
                voice = texttospeech.VoiceSelectionParams(
                    language_code=lang,
                    name=voice_name,
                )
                audio_config = texttospeech.AudioConfig(
                    audio_encoding=texttospeech.AudioEncoding.MP3,
                    speaking_rate=1.0,
                    pitch=0.0,
                    sample_rate_hertz=24000,
                )
                response = client.synthesize_speech(
                    request={"input": input_text, "voice": voice, "audio_config": audio_config}
                )
            except Exception as chirp_err:
                logger.warning(f"Chirp3-HD failed, falling back to Neural2: {chirp_err}")
                fallback_voice = "hi-IN-Neural2-A" if (has_devanagari or is_marathi) else "en-IN-Neural2-D"
                voice = texttospeech.VoiceSelectionParams(
                    language_code=lang,
                    name=fallback_voice,
                )
                response = client.synthesize_speech(
                    request={"input": input_text, "voice": voice, "audio_config": audio_config}
                )
            
            if response.audio_content and len(response.audio_content) > 100:
                logger.info(f"✅ Google Cloud TTS success ({voice_name}): {len(response.audio_content)} bytes")
                return response.audio_content
            else:
                logger.warning("Google TTS returned empty/invalid audio")
                return b""
                
        except Exception as e:
            logger.error(f"Google TTS failed: {e}")
            return b""

    async def text_to_speech(self, text: str, voice_type: str = "female", language: str = "auto") -> bytes:
        """
        Synthesizes text into high-quality speech audio using Google Cloud TTS.
        Exclusively uses natural Indian female/male voices.
        """
        return await self._generate_google_tts(text, voice_type, language)

voice_service = VoiceService()

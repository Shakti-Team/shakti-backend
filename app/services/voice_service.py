import logging
import base64
import os
import re
import hashlib
import asyncio
import httpx
from app.config import settings

# Google Cloud Speech synthesis
try:
    from google.cloud import texttospeech
    GOOGLE_TTS_AVAILABLE = True
except ImportError:
    GOOGLE_TTS_AVAILABLE = False

logger = logging.getLogger(__name__)

# Curated high-definition Google Cloud Chirp 3: HD / Neural2 voice pools
VOICE_POOLS = {
    "mr-IN": {
        "female": ["mr-IN-Chirp3-HD-Aoede", "mr-IN-Chirp3-HD-Achernar", "mr-IN-Chirp3-HD-Callirrhoe", "mr-IN-Wavenet-A"],
        "male": ["mr-IN-Chirp3-HD-Achird", "mr-IN-Chirp3-HD-Alnilam", "mr-IN-Wavenet-B"]
    },
    "hi-IN": {
        "female": ["hi-IN-Chirp3-HD-Aoede", "hi-IN-Chirp3-HD-Achernar", "hi-IN-Chirp3-HD-Callirrhoe", "hi-IN-Neural2-A"],
        "male": ["hi-IN-Chirp3-HD-Achird", "hi-IN-Chirp3-HD-Alnilam", "hi-IN-Neural2-B"]
    },
    "en-IN": {
        "female": ["en-IN-Chirp3-HD-Aoede", "en-IN-Chirp3-HD-Achernar", "en-IN-Chirp-HD-F", "en-IN-Neural2-A"],
        "male": ["en-IN-Chirp3-HD-Achird", "en-IN-Chirp-HD-D", "en-IN-Neural2-B"]
    },
    "ta-IN": {
        "female": ["ta-IN-Chirp3-HD-Aoede", "ta-IN-Chirp3-HD-Achernar", "ta-IN-Chirp3-HD-Callirrhoe", "ta-IN-Wavenet-A"],
        "male": ["ta-IN-Chirp3-HD-Achird", "ta-IN-Chirp3-HD-Alnilam", "ta-IN-Wavenet-B"]
    },
    "te-IN": {
        "female": ["te-IN-Chirp3-HD-Aoede", "te-IN-Chirp3-HD-Achernar", "te-IN-Standard-A"],
        "male": ["te-IN-Chirp3-HD-Achird", "te-IN-Standard-C"]
    },
    "kn-IN": {
        "female": ["kn-IN-Chirp3-HD-Aoede", "kn-IN-Chirp3-HD-Achernar", "kn-IN-Standard-A"],
        "male": ["kn-IN-Chirp3-HD-Achird", "kn-IN-Standard-C"]
    },
    "bn-IN": {
        "female": ["bn-IN-Chirp3-HD-Aoede", "bn-IN-Chirp3-HD-Achernar", "bn-IN-Wavenet-A"],
        "male": ["bn-IN-Chirp3-HD-Achird", "bn-IN-Wavenet-B"]
    },
    "gu-IN": {
        "female": ["gu-IN-Chirp3-HD-Aoede", "gu-IN-Chirp3-HD-Achernar", "gu-IN-Wavenet-A"],
        "male": ["gu-IN-Chirp3-HD-Achird", "gu-IN-Wavenet-B"]
    },
}

# Default ElevenLabs high-quality voices fallback
ELEVENLABS_VOICES = {
    "female": "21m00Tcm4TlvDq8ikWAM",  # Rachel
    "male": "TxGEqn7nUaPPbx7519Jg"      # Josh
}


class VoiceService:
    def __init__(self):
        self.elevenlabs_api_key = settings.ELEVENLABS_API_KEY
        self.base_url = "https://api.elevenlabs.io/v1"
        self.creds_path = self._find_credentials_path()

    def _find_credentials_path(self) -> str | None:
        """Ensures GOOGLE_APPLICATION_CREDENTIALS points to a valid file."""
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        possible_paths = [
            os.getenv("GOOGLE_APPLICATION_CREDENTIALS"),
            getattr(settings, "GOOGLE_APPLICATION_CREDENTIALS", None),
            os.path.join(base_dir, "credentials", "google-tts-key.json"),
            os.path.join(base_dir, "credentials.json"),
            os.path.join(base_dir, "my-key.json"),
            os.path.join(os.path.dirname(base_dir), "Demo Test", "credentials.json"),
        ]
        for path in possible_paths:
            if path and os.path.isfile(path):
                os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = os.path.abspath(path)
                logger.info(f"Loaded Google Cloud TTS credentials from: {path}")
                return os.path.abspath(path)
        return None

    def _clean_text(self, text: str) -> str:
        """Clean text from markdown, think tags, emojis, and unsupported unicode characters."""
        clean_text = re.sub(r'<think>[\s\S]*?</think>', '', text, flags=re.IGNORECASE)
        clean_text = re.sub(r'[*_`#~\[\]\(\)>"]', '', clean_text)
        clean_text = re.sub(r'[\U00010000-\U0010ffff]', '', clean_text)
        clean_text = re.sub(r'[\u2600-\u27bf]', '', clean_text)
        clean_text = re.sub(r'[\u2300-\u23ff]', '', clean_text)
        clean_text = re.sub(r'[\u2b50-\u2b55]', '', clean_text)
        return re.sub(r'\s+', ' ', clean_text).strip()

    def _select_voice_from_pool(self, lang: str, gender_key: str, session_id: str | None = None, specific_voice: str | None = None) -> str:
        """Select a consistent voice for a single session from the curated voice pool."""
        if specific_voice:
            return specific_voice
            
        pool = VOICE_POOLS.get(lang, VOICE_POOLS["en-IN"]).get(gender_key, [])
        if not pool:
            return "en-IN-Chirp3-HD-Aoede" if gender_key == "female" else "en-IN-Neural2-B"

        if session_id:
            # Deterministic hash to maintain consistent voice across entire call/session
            idx = int(hashlib.md5(session_id.encode('utf-8')).hexdigest(), 16) % len(pool)
            return pool[idx]
        
        return pool[0]

    async def _generate_google_tts(
        self, 
        text: str, 
        voice_type: str = "female", 
        language: str = "auto",
        session_id: str | None = None,
        voice_name: str | None = None
    ) -> bytes:
        """
        Generate speech with Google Cloud Text-to-Speech (Chirp3-HD / Neural2 / WaveNet).
        Supports Marathi, Hindi, and English with warm maternal pacing.
        """
        if not GOOGLE_TTS_AVAILABLE:
            logger.warning("google-cloud-texttospeech is not installed")
            return b""

        try:
            clean_text = self._clean_text(text)
            if not clean_text:
                return b""

            if self.creds_path and os.path.isfile(self.creds_path):
                client = texttospeech.TextToSpeechClient.from_service_account_file(self.creds_path)
            else:
                client = texttospeech.TextToSpeechClient()

            input_text = texttospeech.SynthesisInput(text=clean_text)

            # Normalize language with BCP-47
            lang_lower = (language or "auto").lower()
            if "mr" in lang_lower or "marathi" in lang_lower:
                lang = "mr-IN"
            elif "hi" in lang_lower or "hindi" in lang_lower or "hinglish" in lang_lower:
                lang = "hi-IN"
            elif "en" in lang_lower or "english" in lang_lower:
                lang = "en-IN"
            else:
                has_devanagari = any(ord(c) >= 0x0900 and ord(c) <= 0x097F for c in clean_text)
                marathi_keywords = ["आहे", "नाही", "काय", "करतो", "करते", "आणि", "मला", "तुला", "काळजी", "सोबत", "ळ", "कसा", "कशी", "घरी", "बाळा", "बाबांना", "दार"]
                if any(k in clean_text for k in marathi_keywords):
                    lang = "mr-IN"
                elif has_devanagari:
                    lang = "hi-IN"
                else:
                    lang = "hi-IN" if any(w in clean_text.lower() for w in ["kahan", "beta", "theek", "hoon", "aao", "aana", "der", "raha", "jaldi", "dhyan"]) else "en-IN"

            gender_key = "female" if voice_type.lower() == "female" else "male"
            selected_voice = self._select_voice_from_pool(lang, gender_key, session_id=session_id, specific_voice=voice_name)

            try:
                voice = texttospeech.VoiceSelectionParams(
                    language_code=lang,
                    name=selected_voice,
                )
                audio_config = texttospeech.AudioConfig(
                    audio_encoding=texttospeech.AudioEncoding.MP3,
                    speaking_rate=0.92,  # Natural, warm, relaxed human pacing
                    pitch=0.0,
                )
                response = await asyncio.to_thread(
                    client.synthesize_speech,
                    request={"input": input_text, "voice": voice, "audio_config": audio_config}
                )
                if response.audio_content and len(response.audio_content) > 100:
                    logger.info(f"✅ Google Cloud TTS success ({selected_voice}): {len(response.audio_content)} bytes")
                    return response.audio_content
            except Exception as tts_err:
                logger.warning(f"Google TTS voice {selected_voice} failed, trying fallback: {tts_err}")
                voice = texttospeech.VoiceSelectionParams(
                    language_code=lang,
                    ssml_gender=texttospeech.SsmlVoiceGender.FEMALE if gender_key == "female" else texttospeech.SsmlVoiceGender.MALE
                )
                audio_config = texttospeech.AudioConfig(audio_encoding=texttospeech.AudioEncoding.MP3, speaking_rate=0.92)
                response = await asyncio.to_thread(
                    client.synthesize_speech,
                    request={"input": input_text, "voice": voice, "audio_config": audio_config}
                )
                if response.audio_content and len(response.audio_content) > 100:
                    return response.audio_content

            return b""

        except Exception as e:
            logger.error(f"Google TTS failed: {e}")
            return b""

    async def text_to_speech(
        self, 
        text: str, 
        voice_type: str = "female", 
        language: str = "auto",
        session_id: str | None = None,
        voice_name: str | None = None
    ) -> bytes:
        """
        Synthesizes text into high-quality speech audio with session consistency.
        Priority: Google Cloud TTS (Chirp3-HD / Neural2) > ElevenLabs (Fallback)
        """
        # PRIORITY 1: Google Cloud TTS
        if GOOGLE_TTS_AVAILABLE:
            google_audio = await self._generate_google_tts(
                text, 
                voice_type=voice_type, 
                language=language, 
                session_id=session_id, 
                voice_name=voice_name
            )
            if google_audio and len(google_audio) > 100:
                return google_audio

        # PRIORITY 2: ElevenLabs Fallback
        has_elevenlabs_key = bool(
            self.elevenlabs_api_key and
            "your_elevenlabs_api_key" not in self.elevenlabs_api_key and
            len(self.elevenlabs_api_key) > 20
        )

        if has_elevenlabs_key:
            logger.info("Trying ElevenLabs TTS fallback")
            voice_id = ELEVENLABS_VOICES.get(voice_type.lower(), ELEVENLABS_VOICES["female"])
            clean_text = self._clean_text(text)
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

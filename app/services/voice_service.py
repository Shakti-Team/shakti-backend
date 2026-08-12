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

# Default ElevenLabs high-quality voices
ELEVENLABS_VOICES = {
    "female": "21m00Tcm4TlvDq8ikWAM",  # Rachel
    "male": "TxGEqn7nUaPPbx7519Jg"      # Josh
}



class VoiceService:
    def __init__(self):
        self.elevenlabs_api_key = settings.ELEVENLABS_API_KEY
        self.base_url = "https://api.elevenlabs.io/v1"

    async def _generate_google_tts(self, text: str, voice_type: str, language: str = "auto") -> bytes:
        """
        Generate speech with Google Cloud Text-to-Speech Neural2 voices.
        Uses WaveNet/Neural2 for Gemini-like natural speech quality.
        """
        if not GOOGLE_TTS_AVAILABLE:
            logger.warning("google-cloud-texttospeech is not installed")
            return b""

        if not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
            logger.warning("GOOGLE_APPLICATION_CREDENTIALS is not set")
            return b""

        try:
            client = texttospeech.TextToSpeechClient()
            
            # Clean text from markdown
            clean_text = text.replace("**", "").replace("*", "").replace("`", "").replace("#", "")
            input_text = texttospeech.SynthesisInput(text=clean_text)

            # Auto-detect language from text
            has_devanagari = any(ord(c) >= 0x0900 and ord(c) <= 0x097F for c in text)
            
            # Marathi detection
            marathi_keywords = ["आहे", "नाही", "काय", "करतो", "करते", "आणि", "मला", "तुला", "काळजी", "सोबत", "ळ"]
            is_marathi = has_devanagari and any(kw in text for kw in marathi_keywords)
            
            # Select language and BEST QUALITY Neural2/Journey/Studio voices
            gender = "FEMALE" if voice_type.lower() == "female" else "MALE"
            
            if is_marathi:
                lang = "mr-IN"
                # Ultra-realistic Marathi Chirp3-HD voices
                voice_name = "mr-IN-Chirp3-HD-Aoede" if gender == "FEMALE" else "mr-IN-Chirp3-HD-Orus"
                logger.info(f"Using Marathi Chirp3-HD voice: {voice_name}")
            elif has_devanagari:
                lang = "hi-IN"
                # Ultra-realistic Hindi Chirp3-HD voices (BEST for natural Hindi)
                if gender == "FEMALE":
                    voice_name = "hi-IN-Chirp3-HD-Aoede"  # Premium female Hindi voice
                else:
                    voice_name = "hi-IN-Chirp3-HD-Orus"  # Premium male Hindi voice
                logger.info(f"Using Hindi Chirp3-HD voice (Ultra-real): {voice_name}")
            else:
                lang = "en-IN"
                # Ultra-realistic English Indian Chirp3-HD voices
                if gender == "FEMALE":
                    voice_name = "en-IN-Chirp3-HD-Aoede"  # Natural Indian English female
                else:
                    voice_name = "en-IN-Chirp3-HD-Orus"  # Natural Indian English male
                logger.info(f"Using English-IN Chirp3-HD voice: {voice_name}")

            voice = texttospeech.VoiceSelectionParams(
                language_code=lang,
                name=voice_name,
            )
            
            # Premium audio config for natural sound (Gemini-like quality)
            audio_config = texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.LINEAR16,
                speaking_rate=1.0,  # Natural speed
                pitch=0.0,  # Natural pitch
                sample_rate_hertz=24000,  # High quality 24kHz
                effects_profile_id=["telephony-class-application"],  # Clear phone quality
            )
            
            response = client.synthesize_speech(
                request={"input": input_text, "voice": voice, "audio_config": audio_config}
            )
            
            if response.audio_content and len(response.audio_content) > 1000:
                logger.info(f"✅ Google Neural2 TTS success: {len(response.audio_content)} bytes")
                return response.audio_content
            else:
                logger.warning("Google TTS returned empty/invalid audio")
                return b""
                
        except Exception as e:
            logger.error(f"Google TTS failed: {e}")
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

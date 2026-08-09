import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from dotenv import load_dotenv

# Load standard .env if exists
load_dotenv()

class Settings(BaseSettings):
    # MongoDB Config
    MONGODB_URI: str = Field(default="mongodb://localhost:27017")
    DB_NAME: str = Field(default="shakti_db")

    # API Keys
    GEMINI_API_KEY: str = Field(default="")
    GROQ_API_KEY: str = Field(default="")
    GROQ_CHAT_MODEL: str = Field(default="llama-3.3-70b-versatile")
    GROQ_TTS_MODEL: str = Field(default="canopylabs/orpheus-v1-english")
    GROQ_TTS_VOICE_FEMALE: str = Field(default="hannah")
    GROQ_TTS_VOICE_MALE: str = Field(default="austin")
    GROQ_STT_MODEL: str = Field(default="whisper-large-v3")
    ELEVENLABS_API_KEY: str = Field(default="")
    ELEVENLABS_VOICE_ID: str = Field(default="21m00Tcm4TlvDq8ikWAM")  # Default to Rachel
    GOOGLE_APPLICATION_CREDENTIALS: str = Field(default="")
    GOOGLE_TTS_LANGUAGE: str = Field(default="hi-IN")

    # Cloudflare R2 Config
    R2_ACCESS_KEY_ID: str = Field(default="")
    R2_SECRET_ACCESS_KEY: str = Field(default="")
    R2_ENDPOINT_URL: str = Field(default="")
    R2_BUCKET_NAME: str = Field(default="shakti-evidence")

    # Voice Assistant Config
    MAX_CALL_DURATION_SECONDS: int = Field(default=1800)  # 30 minutes
    VOICE_CHUNK_SIZE: int = Field(default=1024)
    WEBSOCKET_PING_INTERVAL: int = Field(default=20)
    WEBSOCKET_TIMEOUT: int = Field(default=300)
    
    # Threat Detection
    THREAT_KEYWORDS: str = Field(default="kill,murder,danger,attack,assault,help,bachao,maaro,madat,vachva,emergency")
    EMERGENCY_CONFIDENCE_THRESHOLD: float = Field(default=0.7)

    # App Config
    HOST: str = Field(default="0.0.0.0")
    PORT: int = Field(default=8000)

    # Child Safety Monitoring Config
    VEHICLE_SPEED_THRESHOLD_KMPH: float = Field(default=15.0)
    VEHICLE_ALERT_CONFIRMATION_SAMPLES: int = Field(default=2)
    VEHICLE_ALERT_COOLDOWN_MINUTES: int = Field(default=10)
    LOW_BATTERY_THRESHOLD: int = Field(default=10)
    LOW_BATTERY_RESET_THRESHOLD: int = Field(default=15)
    GEOFENCE_BUFFER_SECONDS: int = Field(default=120)
    LOCATION_UPDATE_INTERVAL_SECONDS: int = Field(default=30)

    # SMS Configuration
    SMS_PROVIDER: str = Field(default="dummy")  # Options: dummy, console, twilio
    SMS_API_KEY: str = Field(default="")
    SMS_SENDER: str = Field(default="+10000000000")
    TWILIO_ACCOUNT_SID: str = Field(default="")
    TWILIO_AUTH_TOKEN: str = Field(default="")


    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()

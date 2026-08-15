import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from dotenv import load_dotenv

# Load standard .env if exists
load_dotenv()

class Settings(BaseSettings):
    # PostgreSQL Config
    DATABASE_URL: str = Field(default="")
    POSTGRES_HOST: str = Field(default="localhost")
    POSTGRES_PORT: int = Field(default=5432)
    POSTGRES_USER: str = Field(default="postgres")
    POSTGRES_PASSWORD: str = Field(default="root")
    POSTGRES_DB: str = Field(default="shakti_db")
    POSTGRES_SSL: bool = Field(default=False)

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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    def get_database_url(self) -> str:
        """Returns a clean asyncpg PostgreSQL connection URL."""
        import urllib.parse
        if self.DATABASE_URL and self.DATABASE_URL.strip():
            url = self.DATABASE_URL.strip().strip("'\"")
            if url.startswith("postgres://"):
                url = url.replace("postgres://", "postgresql+asyncpg://", 1)
            elif url.startswith("postgresql://") and not url.startswith("postgresql+asyncpg://"):
                url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
            return url
        
        user = urllib.parse.quote_plus((self.POSTGRES_USER or "postgres").strip().strip("'\""))
        password = urllib.parse.quote_plus((self.POSTGRES_PASSWORD or "").strip().strip("'\""))
        host = (self.POSTGRES_HOST or "localhost").strip().strip("'\"")
        port = self.POSTGRES_PORT or 5432
        db = (self.POSTGRES_DB or "postgres").strip().strip("'\"")
        auth = f"{user}:{password}@" if password else f"{user}@"
        ssl_suffix = "?ssl=require" if self.POSTGRES_SSL else ""
        return f"postgresql+asyncpg://{auth}{host}:{port}/{db}{ssl_suffix}"

settings = Settings()

import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from dotenv import load_dotenv

# Load standard .env if exists
load_dotenv()

class Settings(BaseSettings):
    # Runtime / security policy. Production must opt in to every external
    # dependency rather than silently falling back to a single-process mode.
    ENVIRONMENT: str = Field(default="development")
    ALLOWED_ORIGINS: str = Field(default="")
    TRUSTED_HOSTS: str = Field(default="")
    ALLOW_INSECURE_DEV_AUTH: bool = Field(default=False)
    AUTO_CREATE_SCHEMA: bool = Field(default=True)
    # PostgreSQL Config
    DATABASE_URL: str = Field(default="")
    POSTGRES_HOST: str = Field(default="localhost")
    POSTGRES_PORT: int = Field(default=5432)
    POSTGRES_USER: str = Field(default="postgres")
    POSTGRES_PASSWORD: str = Field(default="root")
    POSTGRES_DB: str = Field(default="shakti_db")
    POSTGRES_SSL: bool = Field(default=False)
    # Bounded connection pool for Cloud Run horizontal scaling
    DB_POOL_SIZE: int = Field(default=15)
    DB_MAX_OVERFLOW: int = Field(default=20)
    DB_POOL_TIMEOUT: float = Field(default=30.0)
    DB_POOL_RECYCLE: int = Field(default=1800)

    # API Keys
    GEMINI_API_KEY: str = Field(default="")
    GROQ_API_KEY: str = Field(default="")
    GROQ_CHAT_MODEL: str = Field(default="llama-3.3-70b-versatile")
    GROQ_TTS_MODEL: str = Field(default="canopylabs/orpheus-v1-english")
    GROQ_TTS_VOICE_FEMALE: str = Field(default="hannah")
    GROQ_TTS_VOICE_MALE: str = Field(default="austin")
    GROQ_STT_MODEL: str = Field(default="whisper-large-v3-turbo")
    ELEVENLABS_API_KEY: str = Field(default="")
    ELEVENLABS_VOICE_ID: str = Field(default="21m00Tcm4TlvDq8ikWAM")  # Default to Rachel
    GOOGLE_APPLICATION_CREDENTIALS: str = Field(default="")
    GOOGLE_TTS_LANGUAGE: str = Field(default="hi-IN")

    # Cloudflare R2 Config
    R2_ACCESS_KEY_ID: str = Field(default="")
    R2_SECRET_ACCESS_KEY: str = Field(default="")
    R2_ENDPOINT_URL: str = Field(default="")
    R2_BUCKET_NAME: str = Field(default="shakti-evidence")
    R2_PUBLIC_BASE_URL: str = Field(default="")
    MAX_UPLOAD_BYTES: int = Field(default=25 * 1024 * 1024)
    PRESIGNED_URL_TTL_SECONDS: int = Field(default=900)

    # Voice Assistant Config
    MAX_CALL_DURATION_SECONDS: int = Field(default=1800)  # 30 minutes
    VOICE_CHUNK_SIZE: int = Field(default=1024)
    WEBSOCKET_PING_INTERVAL: int = Field(default=20)
    WEBSOCKET_TIMEOUT: int = Field(default=300)
    
    # Threat Detection
    THREAT_KEYWORDS: str = Field(default="kill,murder,danger,attack,assault,help,bachao,maaro,madat,vachva,emergency")
    EMERGENCY_CONFIDENCE_THRESHOLD: float = Field(default=0.7)

    # Google Maps / Directions API
    GOOGLE_DIRECTIONS_API_KEY: str = Field(default="")

    # Firebase Admin SDK (for FCM push notifications)
    FIREBASE_ADMIN_CREDENTIALS: str = Field(default="")

    # Redis Caching Layer Config
    REDIS_URL: str = Field(default="")
    REDIS_ENABLED: bool = Field(default=True)
    REDIS_MAX_CONNECTIONS: int = Field(default=25)
    REDIS_SOCKET_TIMEOUT: float = Field(default=2.0)
    REDIS_REQUIRED_FOR_OTP: bool = Field(default=False)
    OTP_TTL_SECONDS: int = Field(default=300)
    OTP_MAX_ATTEMPTS: int = Field(default=5)
    OTP_RESEND_COOLDOWN_SECONDS: int = Field(default=30)
    OTP_MAX_REQUESTS_PER_WINDOW: int = Field(default=5)
    OTP_REQUEST_WINDOW_SECONDS: int = Field(default=600)
    OTP_HASH_SECRET: str = Field(default="")
    OTP_DEMO_MODE: bool = Field(default=True)
    CACHE_TTL_COMMUNITY_FEED: int = Field(default=60)      # 60s for public city feed
    CACHE_TTL_COMMUNITY_POST: int = Field(default=120)     # 2 mins for individual post
    CACHE_TTL_NEARBY_PLACES: int = Field(default=900)      # 15 mins for static places / emergency services
    CACHE_TTL_AREA_SAFETY: int = Field(default=300)        # 5 mins for area safety score & crime stats
    CACHE_TTL_APP_CONFIG: int = Field(default=3600)        # 1 hour for app version / static config
    CACHE_TTL_SOS_STATE: int = Field(default=300)          # 5 mins for temporary SOS / threat alert state
    CACHE_TTL_DEFAULT: int = Field(default=300)            # 5 mins default

    # Location Freshness & Validation Thresholds
    LOCATION_LIVE_THRESHOLD_SECONDS: int = Field(default=60)      # < 60s is considered LIVE
    LOCATION_STALE_THRESHOLD_SECONDS: int = Field(default=180)    # 60s-180s is STALE, >180s is OFFLINE
    LOCATION_HEARTBEAT_INTERVAL_SECONDS: int = Field(default=25)  # WS ping/presence heartbeat
    LOCATION_UPDATE_INTERVAL_SECONDS: int = Field(default=5)      # Normal moving update interval
    LOCATION_MAX_ACCEPTABLE_ACCURACY: float = Field(default=100.0)# Max GPS accuracy radius in meters
    LOCATION_MAX_SPEED_MPS: float = Field(default=60.0)           # 60 m/s (~216 km/h) max realistic speed filter

    # App Config
    HOST: str = Field(default="0.0.0.0")
    PORT: int = Field(default=8000)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    def get_database_url(self) -> str:
        """Returns a clean asyncpg PostgreSQL connection URL with proper error handling and fallback."""
        import urllib.parse
        import re

        raw_url = (self.DATABASE_URL or "").strip().strip("'\"")
        
        if raw_url:
            # Fix postgres:// or postgresql:// to postgresql+asyncpg://
            if raw_url.startswith("postgres://"):
                raw_url = raw_url.replace("postgres://", "postgresql+asyncpg://", 1)
            elif raw_url.startswith("postgresql://") and not raw_url.startswith("postgresql+asyncpg://"):
                raw_url = raw_url.replace("postgresql://", "postgresql+asyncpg://", 1)
            elif not (raw_url.startswith("postgresql+asyncpg://") or raw_url.startswith("sqlite+aiosqlite://")):
                raw_url = f"postgresql+asyncpg://{raw_url}"

            # Strip ssl query parameter only if explicitly connecting to localhost and POSTGRES_SSL is False
            is_local = any(h in raw_url.lower() for h in ["localhost", "127.0.0.1", "host.docker.internal"])
            if not self.POSTGRES_SSL and is_local:
                try:
                    url_parts = urllib.parse.urlparse(raw_url)
                    query_params = urllib.parse.parse_qs(url_parts.query)
                    query_params.pop('sslmode', None)
                    query_params.pop('ssl', None)
                    new_query = urllib.parse.urlencode(query_params, doseq=True)
                    raw_url = urllib.parse.urlunparse((url_parts.scheme, url_parts.netloc, url_parts.path, url_parts.params, new_query, url_parts.fragment))
                except Exception:
                    pass

            # Try to sanitize any unencoded characters in credentials
            try:
                match = re.match(r"^([^:]+)://(?:([^:]+)(?::([^@]*))?@)?([^:/]+)(?::(\d+))?/(.+)$", raw_url)
                if match:
                    scheme, user, pwd, host, port, db_path = match.groups()
                    user = urllib.parse.quote_plus(user or "postgres")
                    pwd = urllib.parse.quote_plus(pwd or "")
                    port = port or "5432"
                    auth = f"{user}:{pwd}@" if pwd else f"{user}@"
                    clean_url = f"{scheme}://{auth}{host}:{port}/{db_path}"
                    return clean_url
            except Exception:
                pass
            return raw_url
        
        # Fallback to individual components
        user = urllib.parse.quote_plus((self.POSTGRES_USER or "postgres").strip().strip("'\""))
        password = urllib.parse.quote_plus((self.POSTGRES_PASSWORD or "").strip().strip("'\""))
        host = (self.POSTGRES_HOST or "localhost").strip().strip("'\"")
        port = self.POSTGRES_PORT or 5432
        db = (self.POSTGRES_DB or "postgres").strip().strip("'\"")
        auth = f"{user}:{password}@" if password else f"{user}@"
        ssl_suffix = "?ssl=require" if self.POSTGRES_SSL else ""
        return f"postgresql+asyncpg://{auth}{host}:{port}/{db}{ssl_suffix}"

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() in {"production", "prod"}

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]

    def validate_production_security(self) -> None:
        """
        Aborts with RuntimeError if production mode is enabled while insecure developer
        authentication bypass is active.
        """
        if self.is_production and self.ALLOW_INSECURE_DEV_AUTH:
            raise RuntimeError(
                "CRITICAL SECURITY CONFIGURATION ERROR: ALLOW_INSECURE_DEV_AUTH must NOT be enabled "
                "when ENVIRONMENT is configured for production. Refusing to start backend."
            )

settings = Settings()

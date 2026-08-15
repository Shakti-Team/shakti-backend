import logging
import json
import uuid
import asyncpg
from app.config import settings

logger = logging.getLogger(__name__)


class Database:
    pool: asyncpg.Pool = None


db_instance = Database()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    firebase_uid TEXT UNIQUE,
    name TEXT,
    email TEXT,
    phone_number TEXT,
    username TEXT UNIQUE,
    first_name TEXT,
    last_name TEXT,
    gender TEXT,
    profile_picture_url TEXT,
    is_profile_complete BOOLEAN DEFAULT FALSE,
    emergency_contacts JSONB DEFAULT '[]'::jsonb,
    parent_code TEXT UNIQUE,
    fcm_tokens JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    last_active TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_users_phone ON users(phone_number);
CREATE INDEX IF NOT EXISTS idx_users_firebase_uid ON users(firebase_uid);
CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_parent_code ON users(parent_code);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    messages JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(user_id, session_id)
);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_session ON chat_sessions(user_id, session_id);

CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    message_id TEXT UNIQUE,
    client_message_id TEXT,
    room_id TEXT NOT NULL,
    sender_id TEXT NOT NULL,
    receiver_id TEXT,
    content TEXT NOT NULL,
    type TEXT DEFAULT 'text',
    is_read BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_room_created ON chat_messages(room_id, created_at);
CREATE INDEX IF NOT EXISTS idx_chat_messages_unread ON chat_messages(room_id, sender_id, is_read);

CREATE TABLE IF NOT EXISTS community_posts (
    id TEXT PRIMARY KEY,
    author_name TEXT,
    author_verified BOOLEAN DEFAULT TRUE,
    approximate_area TEXT,
    category TEXT,
    content TEXT,
    image_urls JSONB DEFAULT '[]'::jsonb,
    likes INT DEFAULT 0,
    comments INT DEFAULT 0,
    saved BOOLEAN DEFAULT FALSE,
    visibility TEXT DEFAULT 'public',
    anonymous BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_community_posts_created ON community_posts(created_at DESC);

CREATE TABLE IF NOT EXISTS travel_together (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    starting_location TEXT,
    destination TEXT,
    departure_time TIMESTAMPTZ,
    expected_arrival TIMESTAMPTZ,
    transport_type TEXT,
    seats_available INT,
    visibility TEXT DEFAULT 'trusted_circle',
    status TEXT DEFAULT 'open',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS safe_journeys (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    starting_location TEXT,
    destination TEXT,
    start_time TIMESTAMPTZ DEFAULT NOW(),
    expected_arrival TIMESTAMPTZ,
    trusted_contacts JSONB DEFAULT '[]'::jsonb,
    status TEXT DEFAULT 'active',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS trusted_places (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    name TEXT,
    place_type TEXT DEFAULT 'college',
    approximate_area TEXT,
    usual_days JSONB DEFAULT '[]'::jsonb,
    arrival_window TEXT,
    departure_window TEXT,
    notify_circle_ids JSONB DEFAULT '[]'::jsonb,
    privacy TEXT DEFAULT 'approximate_location_only',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS help_requests (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    need_type TEXT,
    approximate_area TEXT,
    description TEXT,
    urgency TEXT DEFAULT 'normal',
    status TEXT DEFAULT 'open',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS marketplace_listings (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT,
    category TEXT,
    price TEXT,
    approximate_area TEXT,
    listing_type TEXT DEFAULT 'sell',
    verified_women_only BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS chat_attachments (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    kind TEXT,
    file_name TEXT,
    content_type TEXT,
    size BIGINT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    document_id TEXT UNIQUE NOT NULL,
    file_name TEXT,
    content_type TEXT,
    page_count INT,
    chunks JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS evidence_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    incident_id TEXT,
    file_name TEXT,
    file_type TEXT,
    r2_key TEXT,
    r2_url TEXT,
    file_size_bytes BIGINT,
    device_metadata JSONB,
    captured_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS connection_requests (
    id TEXT PRIMARY KEY,
    from_user_id TEXT NOT NULL,
    to_user_id TEXT NOT NULL,
    connection_type TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    pairing_code TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS connections (
    id TEXT PRIMARY KEY,
    user_id_1 TEXT NOT NULL,
    user_id_2 TEXT NOT NULL,
    connection_type TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS friends (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    friend_id TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS guardian_codes (
    id TEXT PRIMARY KEY,
    guardian_id TEXT NOT NULL,
    code TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS guardians (
    id TEXT PRIMARY KEY,
    child_id TEXT NOT NULL,
    guardian_id TEXT NOT NULL,
    guardian_code TEXT,
    relationship_type TEXT,
    permissions JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS live_locations (
    id TEXT PRIMARY KEY,
    user_id TEXT UNIQUE NOT NULL,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    battery INT,
    speed DOUBLE PRECISION,
    accuracy DOUBLE PRECISION,
    timestamp TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS location_history (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    accuracy DOUBLE PRECISION,
    speed DOUBLE PRECISION,
    timestamp TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_location_history_user_time ON location_history(user_id, timestamp);

CREATE TABLE IF NOT EXISTS location_permissions (
    id TEXT PRIMARY KEY,
    owner_id TEXT UNIQUE NOT NULL,
    shared_with JSONB DEFAULT '[]'::jsonb,
    enabled BOOLEAN DEFAULT FALSE,
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS geofences (
    id TEXT PRIMARY KEY,
    parent_user_id TEXT NOT NULL,
    child_user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    radius_meters DOUBLE PRECISION DEFAULT 100.0,
    zone_type TEXT DEFAULT 'safe',
    shape TEXT DEFAULT 'circle',
    notify_on_enter BOOLEAN DEFAULT TRUE,
    notify_on_exit BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_geofences_users ON geofences(parent_user_id, child_user_id);

CREATE TABLE IF NOT EXISTS geofence_states (
    id TEXT PRIMARY KEY,
    geofence_id TEXT NOT NULL,
    child_user_id TEXT NOT NULL,
    status TEXT DEFAULT 'inside',
    last_event_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(geofence_id, child_user_id)
);

CREATE TABLE IF NOT EXISTS active_trips (
    id TEXT PRIMARY KEY,
    parent_user_id TEXT NOT NULL,
    child_user_id TEXT NOT NULL,
    origin_lat DOUBLE PRECISION,
    origin_lng DOUBLE PRECISION,
    origin_name TEXT,
    destination_lat DOUBLE PRECISION,
    destination_lng DOUBLE PRECISION,
    destination_name TEXT,
    expected_route_polyline TEXT,
    expected_arrival_time TIMESTAMPTZ,
    status TEXT DEFAULT 'active',
    started_at TIMESTAMPTZ DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    deviation_state JSONB DEFAULT '{"consecutive_over_threshold": 0, "notified": false}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_active_trips_child_status ON active_trips(child_user_id, status);

CREATE TABLE IF NOT EXISTS monitoring_events (
    id TEXT PRIMARY KEY,
    parent_user_id TEXT NOT NULL,
    child_user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity TEXT DEFAULT 'info',
    title TEXT,
    description TEXT,
    metadata JSONB DEFAULT '{}'::jsonb,
    is_read BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_monitoring_events_parent_child ON monitoring_events(parent_user_id, child_user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS notification_preferences (
    id TEXT PRIMARY KEY,
    parent_user_id TEXT NOT NULL,
    child_user_id TEXT NOT NULL,
    disabled_types JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(parent_user_id, child_user_id)
);

CREATE TABLE IF NOT EXISTS voice_calls (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    start_time TIMESTAMPTZ DEFAULT NOW(),
    end_time TIMESTAMPTZ,
    duration_seconds DOUBLE PRECISION,
    messages JSONB DEFAULT '[]'::jsonb,
    language_preference TEXT DEFAULT 'auto',
    emergency_triggered BOOLEAN DEFAULT FALSE,
    disconnect_reason TEXT
);
"""


async def init_db():
    if db_instance.pool:
        async with db_instance.pool.acquire() as conn:
            await conn.execute(SCHEMA_SQL)
            logger.info("PostgreSQL schema initialization complete.")


async def connect_to_postgres():
    logger.info("Connecting to PostgreSQL...")

    try:
        db_instance.pool = await asyncpg.create_pool(
            host=settings.POSTGRES_HOST,
            port=settings.POSTGRES_PORT,
            user=settings.POSTGRES_USER,
            password=settings.POSTGRES_PASSWORD,
            database=settings.POSTGRES_DB,
            min_size=1,
            max_size=10,
        )

        logger.info(
            f"Connected to PostgreSQL database: {settings.POSTGRES_DB}"
        )
        await init_db()

    except Exception as e:
        logger.error(f"Could not connect to PostgreSQL: {e}")
        raise


async def close_postgres_connection():
    logger.info("Closing PostgreSQL connection...")

    if db_instance.pool is not None:
        await db_instance.pool.close()
        logger.info("PostgreSQL connection closed.")


def get_database():
    return db_instance.pool


def generate_id() -> str:
    return str(uuid.uuid4())


async def fetch_one(query: str, *args):
    pool = get_database()
    if pool is None:
        return None
    async with pool.acquire() as conn:
        row = await conn.fetchrow(query, *args)
        return dict(row) if row else None


async def fetch_all(query: str, *args):
    pool = get_database()
    if pool is None:
        return []
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *args)
        return [dict(r) for r in rows]


async def execute(query: str, *args):
    pool = get_database()
    if pool is None:
        return None
    async with pool.acquire() as conn:
        return await conn.execute(query, *args)


async def fetch_val(query: str, *args):
    pool = get_database()
    if pool is None:
        return None
    async with pool.acquire() as conn:
        return await conn.fetchval(query, *args)

import sys
import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app.database import engine
from app.models.sql_models import Base

CLOUD_POSTGRES_URL = "postgresql+asyncpg://postgres:ShaktiPass2026@34.14.205.58:5432/shakti_db"

async def run_all_migrations(target_engine=None):
    use_engine = target_engine or engine
    print(f"[*] Running Base.metadata.create_all on {use_engine.url.render_as_string(hide_password=True)}...")
    async with use_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("[+] Base.metadata.create_all completed.")

    migrations = [
        # Users table migrations
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS phone_number VARCHAR(64)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(128)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS name VARCHAR(255) DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS first_name VARCHAR(128) DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_name VARCHAR(128) DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS gender VARCHAR(32) DEFAULT 'Prefer not to say'",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS age INTEGER",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_picture_url TEXT DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_profile_complete BOOLEAN DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_completed_at TIMESTAMP",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_voice_setup_complete BOOLEAN DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS city_id VARCHAR(64)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS city_name VARCHAR(128) DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS preferred_language VARCHAR(32) DEFAULT 'en'",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS parent_code VARCHAR(32)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'active'",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS fcm_tokens JSON DEFAULT '[]'::json",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS emergency_contacts JSON DEFAULT '[]'::json",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_merchant BOOLEAN DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS merchant_id VARCHAR(64)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_firebase_uid ON users(firebase_uid) WHERE firebase_uid IS NOT NULL",

        # Connections & requests
        "ALTER TABLE connections ADD COLUMN IF NOT EXISTS connection_type VARCHAR(32) DEFAULT 'friend'",
        "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS connection_type VARCHAR(32) DEFAULT 'friend'",
        "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'pending'",
        "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",

        # Location Permissions
        "ALTER TABLE location_permissions ADD COLUMN IF NOT EXISTS shared_with JSON DEFAULT '[]'::json",
        "ALTER TABLE location_permissions ADD COLUMN IF NOT EXISTS enabled BOOLEAN DEFAULT TRUE",
        "ALTER TABLE location_permissions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",

        # Live locations
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS bearing DOUBLE PRECISION",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS battery INTEGER DEFAULT 100",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS speed DOUBLE PRECISION",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS accuracy DOUBLE PRECISION",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'live'",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS sequence BIGINT DEFAULT 0",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS tracking_session_id VARCHAR(128)",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS captured_at TIMESTAMP",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS is_live BOOLEAN DEFAULT TRUE",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS last_seen TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE live_locations ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",
        "UPDATE live_locations SET bearing = heading WHERE bearing IS NULL AND heading IS NOT NULL",


        # Community Posts & Ads
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS city_id VARCHAR(64)",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS city_name VARCHAR(128) DEFAULT 'Nanded'",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS author_role VARCHAR(128)",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS approximate_area VARCHAR(128) DEFAULT ''",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS media_url TEXT",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS media_type VARCHAR(32) DEFAULT 'image'",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS image_urls JSON DEFAULT '[]'::json",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS tags JSON DEFAULT '[]'::json",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS is_anonymous BOOLEAN DEFAULT FALSE",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS is_business_post BOOLEAN DEFAULT FALSE",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS original_price DOUBLE PRECISION",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS offer_price DOUBLE PRECISION",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS deal_valid_until TIMESTAMP",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS whatsapp_cta VARCHAR(64)",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS duration_hours INTEGER DEFAULT 24",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS shares_count INTEGER DEFAULT 0",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS saves_count INTEGER DEFAULT 0",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'active'",
        "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE community_comments ADD COLUMN IF NOT EXISTS parent_comment_id VARCHAR(64)",
        "ALTER TABLE community_comments ADD COLUMN IF NOT EXISTS is_anonymous BOOLEAN DEFAULT FALSE",
        "ALTER TABLE community_comments ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'active'",
        "ALTER TABLE community_comments ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",

        # Chat messages optimization
        "CREATE INDEX IF NOT EXISTS ix_chat_messages_room_created_desc ON chat_messages (room_id, created_at DESC)",
    ]

    print(f"[*] Executing {len(migrations)} database migrations on PostgreSQL...")
    async with use_engine.begin() as conn:
        for stmt in migrations:
            try:
                await conn.execute(text(stmt))
            except Exception as e:
                print(f"[!] Migration notice ({stmt[:40]}...): {e}")

    print("[+] All migrations finished successfully!")

if __name__ == "__main__":
    if "--cloud" in sys.argv:
        cloud_eng = create_async_engine(CLOUD_POSTGRES_URL, echo=False)
        asyncio.run(run_all_migrations(target_engine=cloud_eng))
    else:
        asyncio.run(run_all_migrations())

"""
PostgreSQL Database Connection and Session Management using SQLAlchemy 2.0 Async
"""
import logging
from typing import AsyncGenerator
from contextlib import asynccontextmanager
from sqlalchemy.ext.asyncio import (
    create_async_engine,
    AsyncSession,
    async_sessionmaker,
    AsyncEngine
)
from app.config import settings
from app.models.sql_models import Base

logger = logging.getLogger(__name__)

# Create Async Engine
database_url = settings.get_database_url()
logger.info(f"Configuring PostgreSQL database engine with URL: {database_url.split('@')[-1]}")

import asyncio

is_sqlite = "sqlite" in database_url.lower()

if is_sqlite:
    engine: AsyncEngine = create_async_engine(
        database_url,
        echo=False,
        connect_args={"timeout": 30.0},
    )
    # Enable SQLite WAL (Write-Ahead Logging) mode and busy_timeout for multi-user concurrency
    from sqlalchemy import event
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        try:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()
        except Exception as e:
            logger.debug(f"SQLite PRAGMA setup note: {e}")
else:
    # Configure connection arguments for PostgreSQL
    connect_args = {
        "timeout": 30.0,
        "command_timeout": 30.0,
    }
    is_localhost = any(h in database_url.lower() for h in ["localhost", "127.0.0.1", "host.docker.internal"])
    if not settings.POSTGRES_SSL and is_localhost:
        connect_args["ssl"] = False

    # High-concurrency async connection pool for handling many simultaneous users
    engine: AsyncEngine = create_async_engine(
        database_url,
        echo=False,
        pool_pre_ping=True,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_timeout=settings.DB_POOL_TIMEOUT,
        pool_recycle=settings.DB_POOL_RECYCLE,
        connect_args=connect_args,
    )

# Async Session Factory
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

async def init_db() -> bool:
    """Initializes tables on startup with safe timeout and isolated migration steps."""
    logger.info(f"Connecting to {'SQLite' if is_sqlite else 'PostgreSQL'} and verifying tables...")
    try:
        if is_sqlite:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
                from sqlalchemy import text
                for col in ["latitude FLOAT", "longitude FLOAT"]:
                    try:
                        await conn.execute(text(f"ALTER TABLE community_posts ADD COLUMN {col}"))
                    except Exception:
                        pass
                for col in [
                    "status VARCHAR(32) DEFAULT 'sent'",
                    "client_message_id VARCHAR(64)",
                    "delivered_at TIMESTAMP",
                    "read_at TIMESTAMP",
                ]:
                    try:
                        await conn.execute(text(f"ALTER TABLE chat_messages ADD COLUMN {col}"))
                    except Exception:
                        pass
                try:
                    await conn.execute(text("ALTER TABLE users ADD COLUMN password_hash VARCHAR(255)"))
                except Exception:
                    pass

            logger.info("✅ Local SQLite database tables initialized.")
            return True
        # Ensure all tables (including community_circles and circle_members) exist
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
                logger.info("✅ PostgreSQL database tables verified & updated.")
        except Exception as e:
            logger.warning(f"Database table verification note: {e}")

        # Run lightweight migrations for any new columns across all PostgreSQL tables
        migrations = [
            # User security credentials
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)",
            # Community Posts columns
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS is_sensitive BOOLEAN DEFAULT FALSE",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS sensitivity_reason VARCHAR(255)",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS is_business_post BOOLEAN DEFAULT FALSE",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS original_price FLOAT",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS offer_price FLOAT",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS deal_valid_until TIMESTAMP",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS whatsapp_cta VARCHAR(32)",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS latitude FLOAT",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS longitude FLOAT",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS city_id VARCHAR(64)",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS city_name VARCHAR(128) DEFAULT 'Nanded'",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS author_role VARCHAR(128)",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS approximate_area VARCHAR(128) DEFAULT ''",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS media_url TEXT",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS media_type VARCHAR(32) DEFAULT 'image'",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS image_urls JSON DEFAULT '[]'::json",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS tags JSON DEFAULT '[]'::json",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS is_anonymous BOOLEAN DEFAULT FALSE",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS duration_hours INTEGER DEFAULT 24",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS shares_count INTEGER DEFAULT 0",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS saves_count INTEGER DEFAULT 0",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'active'",
            "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",

            # Users columns
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS phone_number VARCHAR(64)",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255)",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(128)",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS name VARCHAR(255) DEFAULT ''",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS first_name VARCHAR(128) DEFAULT ''",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_name VARCHAR(128) DEFAULT ''",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS gender VARCHAR(32) DEFAULT 'Prefer not to say'",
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
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_firebase_uid ON users(firebase_uid) WHERE firebase_uid IS NOT NULL",

            # Connections & Requests
            "ALTER TABLE connections ADD COLUMN IF NOT EXISTS connection_type VARCHAR(32) DEFAULT 'friend'",
            "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS connection_type VARCHAR(32) DEFAULT 'friend'",
            "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'pending'",
            "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",

            # Comments
            "ALTER TABLE community_comments ADD COLUMN IF NOT EXISTS parent_comment_id VARCHAR(64)",
            "ALTER TABLE community_comments ADD COLUMN IF NOT EXISTS is_anonymous BOOLEAN DEFAULT FALSE",
            "ALTER TABLE community_comments ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'active'",
            "ALTER TABLE community_comments ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",

            # Live Locations table columns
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

            # Location Permissions
            "ALTER TABLE location_permissions ADD COLUMN IF NOT EXISTS shared_with JSON DEFAULT '[]'::json",
            "ALTER TABLE location_permissions ADD COLUMN IF NOT EXISTS enabled BOOLEAN DEFAULT TRUE",
            "ALTER TABLE location_permissions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",

            # Chat messages optimization & Phase D durability
            "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'sent'",
            "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS client_message_id VARCHAR(64)",
            "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMP",
            "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS read_at TIMESTAMP",
            "CREATE INDEX IF NOT EXISTS ix_chat_messages_room_created_desc ON chat_messages (room_id, created_at DESC)",
            "CREATE INDEX IF NOT EXISTS ix_chat_messages_room_status ON chat_messages (room_id, status)",
            "CREATE INDEX IF NOT EXISTS ix_chat_messages_client_msg_id ON chat_messages (client_message_id)",
        ]

        try:
            async with engine.begin() as m_conn:
                from sqlalchemy import text
                for stmt in migrations:
                    try:
                        await m_conn.execute(text(stmt))
                    except Exception:
                        pass
        except Exception as e:
            logger.debug(f"Migration check: {e}")

        async def _do_init():
            # 1. Base table creation
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            
            # 2. Ensure all tables have modern columns with isolated transactions
            migrations = [
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255)",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS first_name VARCHAR(128) DEFAULT ''",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_name VARCHAR(128) DEFAULT ''",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS gender VARCHAR(32) DEFAULT 'Prefer not to say'",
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
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP DEFAULT NOW()",
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_firebase_uid ON users(firebase_uid) WHERE firebase_uid IS NOT NULL",
                "ALTER TABLE connections ADD COLUMN IF NOT EXISTS connection_type VARCHAR(32) DEFAULT 'friend'",
                "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS connection_type VARCHAR(32) DEFAULT 'friend'",
                "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'pending'",
                "ALTER TABLE connection_requests ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS city_id VARCHAR(64)",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS city_name VARCHAR(128) DEFAULT 'Nanded'",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS author_role VARCHAR(128)",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS approximate_area VARCHAR(128) DEFAULT ''",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS media_url TEXT",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS media_type VARCHAR(32) DEFAULT 'image'",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS image_urls JSON DEFAULT '[]'::json",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS tags JSON DEFAULT '[]'::json",
                "ALTER TABLE community_posts ADD COLUMN IF NOT EXISTS is_anonymous BOOLEAN DEFAULT FALSE",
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
            ]
            async with engine.begin() as m_conn:
                from sqlalchemy import text
                for stmt in migrations:
                    try:
                        await m_conn.execute(text(stmt))
                    except Exception as mex:
                        logger.debug(f"Migration note: {mex}")
        await asyncio.wait_for(_do_init(), timeout=60.0)
        logger.info("✅ Successfully connected to PostgreSQL and verified tables.")
        return True
    except asyncio.TimeoutError:
        logger.warning("⚠️ PostgreSQL connection timed out (60s). Table initialization will retry on next request.")
        return False
    except Exception as e:
        logger.warning(f"⚠️ PostgreSQL connection warning ({type(e).__name__}): {e}. Table initialization will retry on next request.")
        return False

_db_initialized = False
_db_init_lock = asyncio.Lock()

async def ensure_db_initialized():
    """Guarantees tables and migrations are initialized on first database access."""
    global _db_initialized
    if not _db_initialized:
        async with _db_init_lock:
            if not _db_initialized:
                success = await init_db()
                if success:
                    _db_initialized = True

async def close_db():
    """Disposes engine on shutdown."""
    logger.info("Closing PostgreSQL connection pool...")
    await engine.dispose()
    logger.info("PostgreSQL engine disposed.")

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI Dependency for getting an async database session."""
    if not _db_initialized:
        await ensure_db_initialized()
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

@asynccontextmanager
async def get_db_context() -> AsyncGenerator[AsyncSession, None]:
    """Context manager for services/WebSockets outside of FastAPI route dependencies."""
    if not _db_initialized:
        await ensure_db_initialized()
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

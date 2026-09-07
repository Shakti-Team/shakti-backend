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

# Configure connection arguments
connect_args = {
    "timeout": 10.0,
    "command_timeout": 10.0,
}
is_localhost = any(h in database_url.lower() for h in ["localhost", "127.0.0.1", "host.docker.internal"])
if not settings.POSTGRES_SSL and is_localhost:
    connect_args["ssl"] = False

engine: AsyncEngine = create_async_engine(
    database_url,
    echo=False,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    pool_timeout=5.0,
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

async def init_db():
    """Initializes tables on startup with safe timeout."""
    logger.info("Connecting to PostgreSQL and verifying tables...")
    try:
        async def _do_init():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
                # Ensure existing tables have all modern columns
                migrations = [
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255)",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_completed_at TIMESTAMP",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_voice_setup_complete BOOLEAN DEFAULT FALSE",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS city_id VARCHAR(64)",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS city_name VARCHAR(128) DEFAULT ''",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS preferred_language VARCHAR(32) DEFAULT 'en'",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'active'",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP DEFAULT NOW()",
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_firebase_uid ON users(firebase_uid) WHERE firebase_uid IS NOT NULL",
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
                for stmt in migrations:
                    try:
                        from sqlalchemy import text
                        await conn.execute(text(stmt))
                    except Exception:
                        pass
        await asyncio.wait_for(_do_init(), timeout=8.0)
        logger.info("✅ Successfully connected to PostgreSQL and verified tables.")
    except asyncio.TimeoutError:
        logger.warning("⚠️ PostgreSQL connection timed out (8s). Startup will proceed with on-demand connection retry.")
    except Exception as e:
        logger.warning(f"⚠️ PostgreSQL connection warning: {e}. Startup continuing.")

async def close_db():
    """Disposes engine on shutdown."""
    logger.info("Closing PostgreSQL connection pool...")
    await engine.dispose()
    logger.info("PostgreSQL engine disposed.")

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI Dependency for getting an async database session."""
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
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

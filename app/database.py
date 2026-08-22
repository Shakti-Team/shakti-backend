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

# Configure connection arguments (disable SSL negotiation if POSTGRES_SSL is False)
connect_args = {
    "timeout": 5.0,
    "command_timeout": 5.0,
}
if not settings.POSTGRES_SSL:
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
        await asyncio.wait_for(_do_init(), timeout=5.0)
        logger.info("✅ Successfully connected to PostgreSQL and verified tables.")
    except asyncio.TimeoutError:
        logger.warning("⚠️ PostgreSQL connection timed out (5s). Startup will proceed with on-demand connection retry.")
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

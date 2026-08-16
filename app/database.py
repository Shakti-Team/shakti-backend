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

# Configure connection arguments (disable SSL negotiation if POSTGRES_SSL is False)
connect_args = {}
if not settings.POSTGRES_SSL and not ("ssl=require" in database_url or "ssl=true" in database_url.lower()):
    connect_args["ssl"] = False

engine: AsyncEngine = create_async_engine(
    database_url,
    echo=False,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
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
    """Initializes tables on startup."""
    logger.info("Connecting to PostgreSQL and creating tables if not present...")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Successfully connected to PostgreSQL and verified tables.")
    except Exception as e:
        logger.error(f"Error during PostgreSQL table initialization: {e}")
        raise e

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

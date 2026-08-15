import logging
from motor.motor_asyncio import AsyncIOMotorClient
from app.config import settings

logger = logging.getLogger(__name__)

class Database:
    client: AsyncIOMotorClient = None
    db = None

db_instance = Database()

async def connect_to_mongo():
    logger.info("Connecting to MongoDB...")
    try:
<<<<<<< Updated upstream
        db_instance.client = AsyncIOMotorClient(settings.MONGODB_URI)
        db_instance.db = db_instance.client[settings.DB_NAME]
        logger.info(f"Connected to MongoDB database: {settings.DB_NAME}")
=======
        ssl_mode = "require" if settings.POSTGRES_SSL else None

        if settings.DATABASE_URL and settings.DATABASE_URL.strip():
            dsn = settings.DATABASE_URL.strip()
            if dsn.startswith("postgres://"):
                dsn = dsn.replace("postgres://", "postgresql://", 1)
            
            if "sslmode=require" in dsn or "sslmode=verify-full" in dsn:
                ssl_mode = "require"

            logger.info("Connecting via DATABASE_URL...")
            db_instance.pool = await asyncpg.create_pool(
                dsn=dsn,
                ssl=ssl_mode,
                min_size=1,
                max_size=10,
            )
        else:
            logger.info(
                f"Connecting via host={settings.POSTGRES_HOST}, port={settings.POSTGRES_PORT}, user={settings.POSTGRES_USER}, db={settings.POSTGRES_DB}, ssl={bool(ssl_mode)}"
            )
            db_instance.pool = await asyncpg.create_pool(
                host=settings.POSTGRES_HOST,
                port=settings.POSTGRES_PORT,
                user=settings.POSTGRES_USER,
                password=settings.POSTGRES_PASSWORD,
                database=settings.POSTGRES_DB,
                ssl=ssl_mode,
                min_size=1,
                max_size=10,
            )

        logger.info(
            f"Connected to PostgreSQL database successfully."
        )
        await init_db()

>>>>>>> Stashed changes
    except Exception as e:
        logger.error(f"Could not connect to MongoDB: {e}")
        raise e

async def close_mongo_connection():
    logger.info("Closing connection to MongoDB...")
    if db_instance.client is not None:
        db_instance.client.close()
        logger.info("MongoDB connection closed.")

def get_database():
    return db_instance.db

"""
Standalone Migration Script: MongoDB -> PostgreSQL for Shakti Backend
This script copies existing documents from local MongoDB 'shakti_db' to PostgreSQL 'shakti_db'.
It is NON-DESTRUCTIVE and does not delete or modify original MongoDB data.
"""
import asyncio
import json
import os
import logging
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("migration")

async def run_migration():
    try:
        import asyncpg
        from motor.motor_asyncio import AsyncIOMotorClient
    except ImportError as e:
        logger.error(f"Missing dependency for migration script: {e}")
        return

    postgres_host = os.getenv("POSTGRES_HOST", "localhost")
    postgres_port = int(os.getenv("POSTGRES_PORT", 5432))
    postgres_user = os.getenv("POSTGRES_USER", "postgres")
    postgres_password = os.getenv("POSTGRES_PASSWORD", "")
    postgres_db = os.getenv("POSTGRES_DB", "shakti_db")
    mongo_uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
    db_name = os.getenv("DB_NAME", "shakti_db")

    logger.info("Connecting to MongoDB and PostgreSQL...")
    mongo_client = AsyncIOMotorClient(mongo_uri)
    mongo_db = mongo_client[db_name]

    pg_pool = await asyncpg.create_pool(
        host=postgres_host,
        port=postgres_port,
        user=postgres_user,
        password=postgres_password,
        database=postgres_db
    )

    # 1. Users
    try:
        users = await mongo_db["users"].find().to_list(1000)
        logger.info(f"Found {len(users)} users in MongoDB.")
        async with pg_pool.acquire() as conn:
            for u in users:
                user_id = str(u.get("_id"))
                fb_uid = u.get("firebase_uid") or user_id
                contacts = json.dumps(u.get("emergency_contacts", []))
                await conn.execute(
                    """INSERT INTO users (id, firebase_uid, name, email, phone_number, username, first_name, last_name, gender, profile_picture_url, is_profile_complete, emergency_contacts, created_at, last_active)
                       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12::jsonb, $13, $14)
                       ON CONFLICT (id) DO NOTHING""",
                    user_id, fb_uid, u.get("name"), u.get("email"), u.get("phone_number"),
                    u.get("username"), u.get("first_name"), u.get("last_name"), u.get("gender"),
                    u.get("profile_picture_url"), u.get("is_profile_complete", False),
                    contacts, u.get("created_at") or datetime.utcnow(), u.get("last_active") or datetime.utcnow()
                )
        logger.info("Users migration completed.")
    except Exception as e:
        logger.error(f"Error migrating users: {e}")

    # 2. Chat Messages
    try:
        messages = await mongo_db["chat_messages"].find().to_list(5000)
        logger.info(f"Found {len(messages)} chat messages in MongoDB.")
        async with pg_pool.acquire() as conn:
            for m in messages:
                msg_id = str(m.get("message_id") or m.get("_id"))
                rec_id = str(m.get("_id"))
                created = m.get("created_at") or m.get("timestamp") or datetime.utcnow()
                if isinstance(created, str):
                    try:
                        created = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    except Exception:
                        created = datetime.utcnow()
                await conn.execute(
                    """INSERT INTO chat_messages (id, message_id, client_message_id, room_id, sender_id, receiver_id, content, type, is_read, created_at)
                       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                       ON CONFLICT (id) DO NOTHING""",
                    rec_id, msg_id, m.get("client_message_id"), m.get("room_id", "default"),
                    m.get("sender_id", ""), m.get("receiver_id"), m.get("content", ""),
                    m.get("type", "text"), bool(m.get("is_read", False)), created
                )
        logger.info("Chat messages migration completed.")
    except Exception as e:
        logger.error(f"Error migrating chat messages: {e}")

    await pg_pool.close()
    logger.info("Migration finished successfully.")

if __name__ == "__main__":
    asyncio.run(run_migration())

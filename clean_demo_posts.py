"""
Clean Demo Posts Script for Shakti PostgreSQL Database
Usage: python clean_demo_posts.py
"""
import asyncio
from sqlalchemy import text
from app.database import engine, close_db

async def wipe_demo_posts():
    print("Connecting to PostgreSQL to clean demo community posts...")
    async with engine.begin() as conn:
        res = await conn.execute(
            text("DELETE FROM community_posts WHERE user_id = 'shakti_system' OR id LIKE 'post-%' OR content LIKE '%Pink Haven%' OR content LIKE '%Streetlights between%' OR content LIKE '%Krav Maga%';")
        )
        print(f"[SUCCESS] Cleared {res.rowcount} demo posts from community_posts table.")

    await close_db()

if __name__ == "__main__":
    asyncio.run(wipe_demo_posts())

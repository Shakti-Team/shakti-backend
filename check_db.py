"""
Check DB Script (PostgreSQL)
"""
import asyncio
from sqlalchemy import select
from app.database import AsyncSessionLocal, close_db
from app.models.sql_models import User

async def run():
    async with AsyncSessionLocal() as session:
        stmt = select(User).limit(100)
        res = await session.execute(stmt)
        users = res.scalars().all()
        print(f"Total Users in PostgreSQL: {len(users)}")
        for u in users:
            print(f"ID: {u.id} | FB_UID: {u.firebase_uid} | Username: {u.username} | ParentCode: {u.parent_code}")
    await close_db()

if __name__ == "__main__":
    asyncio.run(run())

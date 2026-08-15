"""
Seed Users Script (PostgreSQL)
"""
import uuid
import asyncio
from sqlalchemy import select
from app.database import AsyncSessionLocal, init_db, close_db
from app.models.sql_models import User

async def seed_users():
    await init_db()
    demo_users = [
        {
            "firebase_uid": str(uuid.uuid4()),
            "username": "demo_parent_123",
            "name": "Demo Parent",
            "first_name": "Demo",
            "last_name": "Parent",
            "is_profile_complete": True,
            "gender": "Female",
            "parent_code": "SHK-DEMO1"
        },
        {
            "firebase_uid": str(uuid.uuid4()),
            "username": "demo_child_456",
            "name": "Demo Child",
            "first_name": "Demo",
            "last_name": "Child",
            "is_profile_complete": True,
            "gender": "Male",
            "parent_code": "SHK-DEMO2"
        },
        {
            "firebase_uid": str(uuid.uuid4()),
            "username": "demo_friend_789",
            "name": "Demo Friend",
            "first_name": "Demo",
            "last_name": "Friend",
            "is_profile_complete": True,
            "gender": "Non-Binary",
            "parent_code": "SHK-DEMO3"
        }
    ]

    async with AsyncSessionLocal() as session:
        for u_data in demo_users:
            stmt = select(User).where(User.username == u_data["username"])
            res = await session.execute(stmt)
            if not res.scalars().first():
                user = User(**u_data)
                session.add(user)
                print(f"Inserted: {u_data['username']}")
            else:
                print(f"Already exists: {u_data['username']}")
        await session.commit()

    await close_db()

if __name__ == "__main__":
    asyncio.run(seed_users())

"""
Fix Guardians and Connection Requests Script
"""
import asyncio
from sqlalchemy import select, update, delete
from app.database import AsyncSessionLocal, close_db
from app.models.sql_models import User, Guardian, ConnectionRequest, Connection

async def run():
    async with AsyncSessionLocal() as session:
        print("--- Fixing Reversed Guardians ---")
        cr_stmt = select(ConnectionRequest).where(
            ConnectionRequest.connection_type.in_(["parent", "guardian"]),
            ConnectionRequest.status == "accepted"
        )
        cr_res = await session.execute(cr_stmt)
        reqs = cr_res.scalars().all()
        for r in reqs:
            parent_uid = r.from_user_id
            child_uid = r.to_user_id
            
            # Check if there is an inverted row
            inv_stmt = select(Guardian).where(
                Guardian.guardian_id == child_uid,
                Guardian.child_id == parent_uid
            )
            inv_res = await session.execute(inv_stmt)
            inv_g = inv_res.scalars().first()
            if inv_g:
                print(f"Fixing inverted guardian row: setting guardian_id={parent_uid}, child_id={child_uid}")
                inv_g.guardian_id = parent_uid
                inv_g.child_id = child_uid
                await session.commit()
                print("Successfully corrected guardian relationship!")

        print("\n--- Updated Guardians in DB ---")
        g_stmt = select(Guardian)
        g_res = await session.execute(g_stmt)
        guardians = g_res.scalars().all()
        for g in guardians:
            print(f"Guardian ID: {g.id} | guardian_id (Parent): {g.guardian_id} | child_id (Child): {g.child_id}")

    await close_db()

if __name__ == "__main__":
    asyncio.run(run())

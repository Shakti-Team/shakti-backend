import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

async def run():
    client = AsyncIOMotorClient('mongodb://localhost:27017')
    db = client['shakti_db']
    users = await db['users'].find().to_list(100)
    for u in users:
        print(f"ID: {u.get('_id')} | FB_UID: {u.get('firebase_uid')} | Username: {u.get('username')}")

asyncio.run(run())

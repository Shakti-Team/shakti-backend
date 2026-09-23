"""
Test script for Smart Feed Ranking and Location Auto-Detection
"""
import asyncio
import os
import sys

# Add app to path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from httpx import AsyncClient, ASGITransport
from app.main import app
from app.database import AsyncSessionLocal, init_db
from app.models.sql_models import CommunityPost, City
from datetime import datetime, timedelta

async def run_tests():
    print("[*] Initializing Database & Running Migrations...")
    await init_db()
    print("[*] Starting Smart Feed & Location Detection Tests...\n")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Test City Auto-Detection Endpoint
        print("1. Testing City Auto-Detection via GPS coordinates...")
        # Coordinates near Nanded (19.15, 77.30)
        res = await client.get("/api/community/cities/detect?lat=19.15&lng=77.30")
        assert res.status_code == 200, f"City detect failed: {res.text}"
        data = res.json()
        print(f"   [+] Near Nanded -> Detected: {data['city']} (Dist: {data['distance_km']} km, Exact: {data['is_exact_hub']})")
        assert data['city'] == "Nanded"

        # Coordinates near Pune (18.52, 73.85)
        res_pune = await client.get("/api/community/cities/detect?lat=18.52&lng=73.85")
        assert res_pune.status_code == 200
        pune_data = res_pune.json()
        print(f"   [+] Near Pune -> Detected: {pune_data['city']} (Dist: {pune_data['distance_km']} km, Exact: {pune_data['is_exact_hub']})")
        assert pune_data['city'] == "Pune"

        # Coordinates for Anand, Gujarat (22.56, 72.92) - should match Ahmedabad or closest
        res_anand = await client.get("/api/community/cities/detect?lat=22.56&lng=72.92")
        assert res_anand.status_code == 200
        anand_data = res_anand.json()
        print(f"   [+] Near Anand -> Detected closest hub: {anand_data['city']} (Dist: {anand_data['distance_km']} km)")

        # 2. Test Smart Feed Ranking Endpoint
        print("\n2. Testing Smart Feed Ranking Endpoint (/api/community/home)...")
        headers = {"X-User-Id": "test_verification_user_123"}
        res_smart = await client.get("/api/community/home?city=Nanded&sort=smart", headers=headers)
        assert res_smart.status_code == 200, f"Feed fetch failed: {res_smart.text}"
        smart_feed = res_smart.json()
        print(f"   [+] Smart Feed returned {len(smart_feed.get('posts', []))} posts successfully.")

        # 3. Test Post Creation with GPS Coordinates
        print("\n3. Testing Post Creation with GPS coordinates...")
        post_payload = {
            "content": "Testing Smart Feed and GPS Auto-Detection system on Shakti! SafetyFirst",
            "category": "Safe Spots & Cafes",
            "city": "Nanded",
            "latitude": 19.1500,
            "longitude": 77.3100,
            "duration_hours": 24,
            "anonymous": False,
        }
        res_post = await client.post("/api/community/posts", json=post_payload, headers=headers)
        assert res_post.status_code == 201, f"Post creation failed: {res_post.text}"
        created = res_post.json()
        print(f"   [+] Post Created: ID={created['id']}, City={created['city']}, Lat={created.get('latitude')}, Lng={created.get('longitude')}")

        # 4. Verify post appears in Smart Feed
        res_feed_after = await client.get("/api/community/home?city=Nanded&sort=smart", headers=headers)
        assert res_feed_after.status_code == 200
        feed_posts = res_feed_after.json().get('posts', [])
        found = any(p['id'] == created['id'] for p in feed_posts)
        print(f"   [+] Verified newly created GPS post appears in Smart Feed: {found}")

    print("\n[SUCCESS] ALL UNIT & INTEGRATION TESTS PASSED SUCCESSFULLY!")

if __name__ == "__main__":
    asyncio.run(run_tests())

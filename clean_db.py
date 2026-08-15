"""
Database Cleanup Script for Shakti Backend (PostgreSQL)
Usage:
    python clean_db.py --all           # Cleans all tables including users
    python clean_db.py --connections   # Cleans only connections, guardians, geofences, trips, history (keeps users)
"""
import sys
import asyncio
from sqlalchemy import text
from app.database import engine, close_db
from app.config import settings

async def clean_database(wipe_users: bool = False):
    print(f"Connecting to PostgreSQL: {settings.get_database_url().split('@')[-1]}")

    tables_to_clean = [
        "connections",
        "connection_requests",
        "guardians",
        "geofences",
        "geofence_states",
        "geofence_events",
        "active_trips",
        "monitoring_events",
        "live_locations",
        "location_history",
        "location_permissions",
        "chat_messages",
        "trusted_places",
        "notification_preferences",
        "safe_journeys",
        "travel_together",
        "help_requests",
        "marketplace_listings",
        "evidence",
        "community_comments",
        "community_posts",
        "documents",
        "voice_calls"
    ]

    if wipe_users:
        tables_to_clean.append("users")

    print("\n--- Cleaning PostgreSQL Tables ---")
    async with engine.begin() as conn:
        for tbl in tables_to_clean:
            try:
                res = await conn.execute(text(f"DELETE FROM {tbl};"))
                print(f"[OK] Cleared table '{tbl}' ({res.rowcount} rows deleted)")
            except Exception as e:
                print(f"[FAIL] Table '{tbl}' error: {e}")

    print("\n[SUCCESS] PostgreSQL Database cleanup completed successfully!")
    await close_db()

if __name__ == "__main__":
    wipe_all = False
    if len(sys.argv) > 1:
        if sys.argv[1] in ("--all", "-a"):
            wipe_all = True
        elif sys.argv[1] in ("--connections", "-c"):
            wipe_all = False
        else:
            print("Unknown argument. Use --all or --connections")
            sys.exit(1)
    else:
        wipe_all = False

    asyncio.run(clean_database(wipe_users=wipe_all))

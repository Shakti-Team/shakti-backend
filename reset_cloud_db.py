"""
Database Reset Script for Shakti Backend (PostgreSQL & SQLite)
==============================================================
WARNING: This script drops all tables, sequences, indexes and data,
and rebuilds the entire database schema completely fresh from SQLAlchemy models.

Usage:
    # Reset Google Cloud VM Database directly from local PC or VM:
    python reset_cloud_db.py --cloud --confirm

    # Reset whatever database is in current .env:
    python reset_cloud_db.py --confirm
"""
import sys
import asyncio
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app.database import engine as default_engine
from app.models.sql_models import Base
from migrate_cloud_db import run_all_migrations, CLOUD_POSTGRES_URL

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("db_reset")

async def reset_database(target_engine=None, seed_demo: bool = False):
    use_engine = target_engine or default_engine
    print("=" * 60)
    print("[!] SHAKTI BACKEND: FULL DATABASE RESET")
    print("=" * 60)
    print(f"Target Database Engine: {use_engine.url.render_as_string(hide_password=True)}")

    async with use_engine.begin() as conn:
        dialect_name = use_engine.dialect.name
        if dialect_name == "postgresql":
            print("[*] Dropping and recreating 'public' schema (PostgreSQL cascade drop)...")
            await conn.execute(text("DROP SCHEMA public CASCADE;"))
            await conn.execute(text("CREATE SCHEMA public;"))
            await conn.execute(text("GRANT ALL ON SCHEMA public TO CURRENT_USER;"))
            await conn.execute(text("GRANT ALL ON SCHEMA public TO public;"))
            print("[+] PostgreSQL public schema wiped cleanly.")
        else:
            print(f"[*] Dropping all tables using metadata ({dialect_name})...")
            await conn.run_sync(Base.metadata.drop_all)
            print("[+] Metadata drop_all complete.")

        print("[*] Recreating all tables from latest SQLAlchemy models...")
        await conn.run_sync(Base.metadata.create_all)
        print("[+] Base.metadata.create_all completed successfully.")

    print("[*] Applying extra indexes and database migrations...")
    await run_all_migrations(target_engine=use_engine)

    if seed_demo:
        print("[*] Seeding demo users...")
        try:
            from seed_users import seed_users
            await seed_users()
            print("[+] Demo users seeded successfully.")
        except Exception as e:
            print(f"[!] Warning seeding users: {e}")

    print("\n" + "=" * 60)
    print("[+] DATABASE RESET COMPLETED CLEANLY & FRESH!")
    print("=" * 60)

if __name__ == "__main__":
    is_cloud = "--cloud" in sys.argv or "--prod" in sys.argv
    confirm = "--confirm" in sys.argv or "-y" in sys.argv
    seed = "--seed" in sys.argv

    selected_engine = None
    if is_cloud:
        print("[*] Using Google Cloud VM Database directly: 34.14.205.58:5432/shakti_db")
        selected_engine = create_async_engine(CLOUD_POSTGRES_URL, echo=False)

    if not confirm:
        target_name = "GOOGLE CLOUD VM DATABASE" if is_cloud else "CURRENT CONFIGURED DATABASE"
        print("=" * 60)
        print(f"[!] WARNING: THIS WILL DELETE ALL DATA IN {target_name}!")
        print("=" * 60)
        ans = input("Type 'RESET' to confirm dropping and rebuilding the database: ").strip()
        if ans != "RESET":
            print("Operation aborted. No changes were made.")
            sys.exit(0)

    asyncio.run(reset_database(target_engine=selected_engine, seed_demo=seed))

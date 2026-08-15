"""
Test Cloud SQL / PostgreSQL Database Connection Script
Run this script locally to verify your remote Cloud SQL credentials before deploying to Render!

Usage:
    python test_cloud_db.py
    OR
    python test_cloud_db.py --host <IP> --user <USER> --password <PASSWORD> --db <DB_NAME> --port <PORT>
"""
import sys
import os
import argparse
import asyncio
import urllib.parse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

# Ensure UTF-8 output on Windows consoles
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Add current directory to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app.config import settings

async def test_connection(db_url: str):
    print("=" * 60)
    print("[*] Testing Cloud SQL / PostgreSQL Connection...")
    # Mask password for display
    display_url = db_url
    if "@" in display_url and ":" in display_url.split("@")[0]:
        prefix, rest = display_url.split("@", 1)
        scheme_user = prefix.rsplit(":", 1)[0]
        display_url = f"{scheme_user}:******@{rest}"
    print(f"[*] Target: {display_url}")
    print("=" * 60)

    try:
        engine = create_async_engine(
            db_url,
            echo=False,
            pool_pre_ping=True,
            connect_args={"timeout": 15}
        )
        
        async with engine.connect() as conn:
            # 1. Simple query
            result = await conn.execute(text("SELECT version();"))
            version = result.scalar()
            print("[+] Connection SUCCESSFUL!")
            print(f"[+] PostgreSQL Version: {version}\n")

            # 2. Check existing tables
            tables_query = await conn.execute(text("""
                SELECT table_name 
                FROM information_schema.tables 
                WHERE table_schema = 'public' 
                ORDER BY table_name;
            """))
            tables = [row[0] for row in tables_query.fetchall()]
            
            print(f"[+] Tables found in database ({len(tables)}):")
            if tables:
                for t in tables:
                    print(f"   - {t}")
            else:
                print("   (No tables found yet. Tables will be auto-created on first backend run!)")

        await engine.dispose()
        print("\n[SUCCESS] ALL TESTS PASSED! Your Cloud SQL database is ready for backend deployment.")
        return True

    except Exception as e:
        err_msg = str(e)
        print("\n[-] CONNECTION FAILED!")
        print(f"[-] Error Details: {err_msg}\n")
        print("💡 Common Causes & Solutions:")
        print("1. [Cloud SQL Authorized Networks]: In Google Cloud Console -> SQL -> Connections -> Networking -> Authorized networks, make sure your Public IP or 0.0.0.0/0 is added.")
        print("2. [Password Special Characters]: In DATABASE_URL, if password has '@', replace it with '%40'.")
        print("3. [SSL/TLS Required]: If Cloud SQL requires SSL, set POSTGRES_SSL=true or append '?ssl=require' to DATABASE_URL.")
        print("4. [Port/Firewall]: Check if port 5432 is accessible.")
        return False

def build_url(host, port, user, password, db, ssl=False):
    encoded_user = urllib.parse.quote_plus(user)
    encoded_pass = urllib.parse.quote_plus(password)
    ssl_param = "?ssl=require" if ssl else ""
    return f"postgresql+asyncpg://{encoded_user}:{encoded_pass}@{host}:{port}/{db}{ssl_param}"

async def main():
    parser = argparse.ArgumentParser(description="Test Cloud SQL PostgreSQL Connection")
    parser.add_argument("--host", help="Cloud SQL Public IP or Hostname")
    parser.add_argument("--port", type=int, default=5432, help="PostgreSQL Port (default: 5432)")
    parser.add_argument("--user", default="postgres", help="Database User (default: postgres)")
    parser.add_argument("--password", help="Database Password")
    parser.add_argument("--db", default="shakti_db", help="Database Name (default: shakti_db)")
    parser.add_argument("--ssl", action="store_true", help="Enable SSL (default: False)")
    parser.add_argument("--url", help="Full PostgreSQL connection URL")

    args = parser.parse_args()

    if args.url:
        url = args.url
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql://") and not url.startswith("postgresql+asyncpg://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    elif args.host and args.password:
        url = build_url(args.host, args.port, args.user, args.password, args.db, args.ssl)
    else:
        # Fallback to .env configuration
        url = settings.get_database_url()
        print("[*] No CLI arguments passed. Using config from .env file...")

    await test_connection(url)

if __name__ == "__main__":
    asyncio.run(main())

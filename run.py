import uvicorn
import os
import sys
import multiprocessing
from dotenv import load_dotenv

# Ensure safe utf-8 stdout on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Load settings from .env file
load_dotenv()

if __name__ == "__main__":
    # Get the PORT environment variable (default to 8000 if not set, e.g., Render sets PORT dynamically)
    port = int(os.environ.get("PORT", 8000))
    host = os.environ.get("HOST", "0.0.0.0")

    # Production mode flag
    is_production = os.environ.get("ENVIRONMENT", "development").lower() == "production"

    # Calculate optimal worker count for production (can handle 1000+ users)
    # Rule of thumb: (2 x CPU cores) + 1
    workers = int(os.environ.get("WORKERS", multiprocessing.cpu_count() * 2 + 1))

    if is_production:
        print(f"🚀 Starting Shakti Backend in PRODUCTION mode")
        print(f"   Host: {host}")
        print(f"   Port: {port}")
        print(f"   Workers: {workers}")
        print(f"   Max concurrent users: ~{workers * 100}+")

        # Production configuration with multiple workers for scalability
        uvicorn.run(
            "app.main:app",
            host=host,
            port=port,
            workers=workers,
            log_level="info",
            access_log=True,
            limit_concurrency=1000,  # Handle up to 1000 concurrent connections per worker
            limit_max_requests=10000,  # Restart worker after 10k requests to prevent memory leaks
            timeout_keep_alive=30,
        )
    else:
        print(f"🔧 Starting Shakti Backend in DEVELOPMENT mode")
        print(f"   Host: {host}")
        print(f"   Port: {port}")
        print(f"   Hot reload: enabled")

        # Development configuration with hot reload
        uvicorn.run(
            "app.main:app",
            host=host,
            port=port,
            reload=True,
            log_level="debug"
        )

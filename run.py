import uvicorn
import os
from dotenv import load_dotenv

# Load settings from .env file
load_dotenv()

if __name__ == "__main__":
    # Get the PORT environment variable (default to 8000 if not set, e.g., Render sets PORT dynamically)
    port = int(os.environ.get("PORT", 8000))
    host = os.environ.get("HOST", "0.0.0.0")
    
    print(f"Starting Shakti Backend on http://{host}:{port}")
    uvicorn.run("app.main:app", host=host, port=port, reload=True)

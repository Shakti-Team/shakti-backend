import asyncio
import sys
import os

# Append project root to sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import settings
from app.database import engine, close_db
from app.services.gemini_service import gemini_service
from app.services.voice_service import voice_service
from app.services.storage_service import storage_service
from sqlalchemy import text

async def test_all_services():
    print("==================================================")
    print("     SHAKTI BACKEND INTEGRATION SERVICE TEST      ")
    print("==================================================")
    
    print("\n[1] Checking Settings Configuration...")
    print(f" - PostgreSQL URL: {settings.get_database_url().split('@')[-1]}")
    print(f" - Gemini API Configured: {bool(settings.GEMINI_API_KEY)}")
    print(f" - ElevenLabs API Configured: {bool(settings.ELEVENLABS_API_KEY)}")
    print(f" - ElevenLabs Voice ID: {settings.ELEVENLABS_VOICE_ID}")
    print(f" - Cloudflare R2 Configured: {bool(settings.R2_ACCESS_KEY_ID)}")

    print("\n[2] Testing PostgreSQL Database Connection...")
    try:
        async with engine.connect() as conn:
            res = await conn.execute(text("SELECT 1"))
            print(" -> PostgreSQL Database Connected Successfully!")
    except Exception as e:
        print(f" -> PostgreSQL Database Connection Error: {e}")

    print("\n[3] Testing Google Gemini API...")
    test_prompt = "I feel someone is following me on a dark street, what should I do?"
    print(f" Sending prompt: '{test_prompt}'")
    try:
        reply = await gemini_service.generate_response(test_prompt)
        print(" --- Gemini Response (Snippet) ---")
        print("\n".join(reply.split("\n")[:8]))
        print(" ---------------------------------")
    except Exception as e:
        print(f" -> Gemini Error: {e}")

    print("\n[4] Testing ElevenLabs Text-to-Speech API...")
    if not settings.ELEVENLABS_API_KEY:
        print(" -> Skipped (ElevenLabs API Key not configured)")
    else:
        test_speech_text = "I am on the line with you. Stay safe."
        audio_bytes = await voice_service.text_to_speech(test_speech_text)
        if audio_bytes:
            print(f" -> Success! Generated {len(audio_bytes)} bytes of audio data.")
        else:
            print(" -> Failed to generate audio. Check your ElevenLabs key/limits.")

    print("\n[5] Testing Cloudflare R2 Storage Service...")
    if not storage_service.initialized:
        print(" -> Skipped (Cloudflare R2 Storage not configured)")
    else:
        upload_url = storage_service.generate_presigned_upload_url("test_file.txt", "text/plain")
        download_url = storage_service.generate_presigned_download_url("test_file.txt")
        print(f" - Pre-signed Upload URL: {upload_url[:80]}...")
        print(f" - Pre-signed Download URL: {download_url[:80]}...")
        print(" -> Storage Service verification complete.")

    await close_db()
    print("\n==================================================")
    print("               TEST VERIFICATION DONE             ")
    print("==================================================")

if __name__ == "__main__":
    asyncio.run(test_all_services())

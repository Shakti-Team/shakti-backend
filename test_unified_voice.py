import asyncio
from app.services.voice_service import voice_service
from app.services.gemini_service import gemini_service

async def main():
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    print("--- 1. Testing LLM Response (Groq / Gemini) ---")
    reply = await gemini_service.generate_response("Hello, tell me 1 short safety tip in Marathi.")
    print(f"Reply: {reply}")

    print("\n--- 2. Testing Google Cloud WaveNet TTS (Marathi) ---")
    audio = await voice_service.text_to_speech("नमस्कार, मी शक्ती आहे. काळजी करू नका.", voice_type="female")
    print(f"TTS Audio Bytes: {len(audio) if audio else 0}")
    if audio:
        with open("test_output.mp3", "wb") as f:
            f.write(audio)
        print("Saved test_output.mp3 successfully!")

if __name__ == "__main__":
    asyncio.run(main())

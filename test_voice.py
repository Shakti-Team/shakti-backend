"""
🎙️ Voice Quality Test Script
Test different TTS services and compare quality
"""
import asyncio
import os
from app.services.voice_service import voice_service

# Test sentences in different languages
TEST_SENTENCES = {
    "hindi": "नमस्ते, मैं शक्ति हूँ। आपकी सुरक्षा मेरी प्राथमिकता है। कैसे मदद कर सकती हूँ?",
    "english": "Hello, I am Shakti. Your safety is my priority. How can I help you today?",
    "marathi": "नमस्कार, मी शक्ती आहे. तुमची सुरक्षा ही माझी जबाबदारी आहे.",
    "hinglish": "Hi! Main Shakti hoon. Aapki safety mere liye bahut important hai.",
}

async def test_voice_quality():
    """Test voice generation for all languages"""
    print("🎙️ Starting Voice Quality Test...\n")
    print("=" * 60)
    
    for lang, text in TEST_SENTENCES.items():
        print(f"\n📝 Testing: {lang.upper()}")
        print(f"Text: {text[:50]}...")
        
        try:
            # Generate audio
            audio_data = await voice_service.text_to_speech(
                text=text,
                voice_type="female",
                language="auto"
            )
            
            if audio_data and len(audio_data) > 1000:
                # Save to file
                filename = f"test_voice_{lang}.wav"
                with open(filename, "wb") as f:
                    f.write(audio_data)
                
                print(f"✅ Success! Audio size: {len(audio_data)} bytes")
                print(f"📁 Saved to: {filename}")
            else:
                print(f"❌ Failed! Audio too small or empty")
                
        except Exception as e:
            print(f"❌ Error: {e}")
    
    print("\n" + "=" * 60)
    print("\n🎯 Test Complete!")
    print("\n📊 Check the generated .wav files to compare quality:")
    print("   - test_voice_hindi.wav")
    print("   - test_voice_english.wav")
    print("   - test_voice_marathi.wav")
    print("   - test_voice_hinglish.wav")
    print("\n💡 Tip: Play these files and compare with Gemini voice!")

async def test_current_config():
    """Show current TTS configuration"""
    print("\n🔍 Current TTS Configuration:")
    print("=" * 60)
    
    # Check Google Cloud TTS
    google_creds = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if google_creds:
        if os.path.exists(google_creds):
            print("✅ Google Cloud TTS: CONFIGURED")
            print(f"   Credentials: {google_creds}")
        else:
            print("⚠️  Google Cloud TTS: Key file not found!")
            print(f"   Expected at: {google_creds}")
    else:
        print("❌ Google Cloud TTS: NOT CONFIGURED")
        print("   Set GOOGLE_APPLICATION_CREDENTIALS environment variable")
    
    # Check Edge TTS
    try:
        import edge_tts
        print("✅ Microsoft Edge TTS: AVAILABLE (FREE)")
    except ImportError:
        print("❌ Microsoft Edge TTS: NOT INSTALLED")
        print("   Install: pip install edge-tts")
    
    # Check Groq TTS
    from app.config import settings
    if settings.GROQ_API_KEY and len(settings.GROQ_API_KEY) > 20:
        print("✅ Groq TTS: CONFIGURED")
    else:
        print("❌ Groq TTS: NOT CONFIGURED")
    
    # Check ElevenLabs
    if settings.ELEVENLABS_API_KEY and len(settings.ELEVENLABS_API_KEY) > 20:
        print("✅ ElevenLabs TTS: CONFIGURED")
    else:
        print("❌ ElevenLabs TTS: NOT CONFIGURED")
    
    print("=" * 60)

async def main():
    """Main test function"""
    print("\n🎤 SHAKTI VOICE QUALITY TEST TOOL")
    print("=" * 60)
    
    # Show configuration
    await test_current_config()
    
    # Test voice quality
    print("\n" + "=" * 60)
    response = input("\n▶️  Run voice quality test? (y/n): ")
    
    if response.lower() == 'y':
        await test_voice_quality()
    else:
        print("\n✅ Configuration check complete!")
    
    print("\n" + "=" * 60)
    print("🔗 For setup help, see: VOICE_SETUP_GUIDE.md")
    print("=" * 60 + "\n")

if __name__ == "__main__":
    asyncio.run(main())

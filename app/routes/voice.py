from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from app.services.voice_service import voice_service

router = APIRouter(prefix="/api/voice", tags=["Voice"])

@router.get("/tts")
async def text_to_speech(
    text: str = Query(..., description="The text to convert to speech"),
    voice_type: str = Query("female", description="Voice profile to use: 'female' or 'male'")
):
    """
    Converts input text into speech and streams raw audio back.
    Uses Groq TTS first when GROQ_API_KEY is configured, then fallback providers.
    """
    if not text.strip():
        raise HTTPException(status_code=400, detail="Text parameter cannot be empty.")

    audio_bytes = await voice_service.text_to_speech(text, voice_type=voice_type)
    
    if not audio_bytes:
        raise HTTPException(
            status_code=500, 
            detail="Failed to generate audio. Check GROQ_API_KEY or fallback TTS configuration."
        )

    return Response(content=audio_bytes, media_type="audio/wav")

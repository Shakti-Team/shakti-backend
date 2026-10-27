from fastapi import APIRouter, HTTPException, Query, Depends
from fastapi.responses import Response
from app.services.voice_service import voice_service
from app.routes.users import get_current_user_id
from app.services.rate_limiter import rate_limit_voice_tts

router = APIRouter(prefix="/api/voice", tags=["Voice"])

@router.get("/tts")
async def text_to_speech(
    text: str = Query(..., description="The text to convert to speech"),
    voice_type: str = Query("female", description="Voice profile to use: 'female' or 'male'"),
    current_user_id: str = Depends(get_current_user_id),
):
    """
    Converts input text into speech and streams raw audio back.
    Requires verified authentication and enforces per-user rate limiting.
    Uses Groq TTS first when GROQ_API_KEY is configured, then fallback providers.
    """
    if not text or not text.strip():
        raise HTTPException(status_code=400, detail="Text parameter cannot be empty.")

    clean_text = text.strip()
    if len(clean_text) > 1000:
        raise HTTPException(
            status_code=400, 
            detail="Text parameter exceeds maximum allowable limit of 1000 characters."
        )

    await rate_limit_voice_tts(current_user_id)

    audio_bytes = await voice_service.text_to_speech(clean_text, voice_type=voice_type)
    
    if not audio_bytes:
        raise HTTPException(
            status_code=500, 
            detail="Failed to generate audio. Check GROQ_API_KEY or fallback TTS configuration."
        )

    return Response(content=audio_bytes, media_type="audio/wav")

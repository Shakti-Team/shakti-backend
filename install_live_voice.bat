@echo off
echo ============================================================
echo   Shakti Live Voice Chat - Dependency Installer
echo ============================================================
echo.

echo Installing PyAudio (microphone support)...
pip install pipwin
pipwin install pyaudio
echo.

echo Installing audio playback libraries...
pip install pydub
echo.

echo Installing WebSocket client...
pip install websockets
echo.

echo ============================================================
echo Installation complete!
echo.
echo Next steps:
echo 1. Make sure ffmpeg is installed
echo 2. Start backend: uvicorn app.main:app --reload
echo 3. Run: python live_voice_chat.py
echo ============================================================
pause

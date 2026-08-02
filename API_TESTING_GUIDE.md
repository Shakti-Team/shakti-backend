# 🧪 Shakti Voice Assistant - API Testing Guide

## 🚀 Quick Setup

### 1. Start the Backend Server
```bash
cd shakti-backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Expected output:
```
INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
INFO:     Started reloader process
INFO:     Started server process
INFO:     Waiting for application startup.
INFO:     Application startup complete.
```

### 2. Verify Server Health
```bash
curl http://localhost:8000/
```

Expected response:
```json
{
  "status": "online",
  "service": "Shakti Safety Backend",
  "version": "1.0.0",
  "gemini_api_active": true,
  "groq_tts_active": true,
  "local_uploads_active": true
}
```

---

## 🎤 Test Voice Assistant WebSocket

### Method 1: Python Test Script (Recommended)

Run the provided test script:
```bash
cd shakti-backend
python test_voice_websocket.py
```

This will:
- ✅ Connect to WebSocket
- ✅ Send test messages in English and Hindi
- ✅ Receive AI responses
- ✅ Test emergency detection
- ✅ Show all message types

**Expected Output:**
```
🌸 Shakti Voice Assistant Test 🌸
============================================================

🎤 Connecting to Shakti Voice Assistant...
URI: ws://localhost:8000/api/voice/stream?user_id=test_user_123

✅ {'type': 'connected', 'session_id': '...', 'message': 'Voice call connected. Start speaking!'}
Session ID: abc-123-xyz

============================================================
Test 1: User says: 'Hello, I need help'
============================================================
🤔 Shakti is thinking...
Hello! I'm here to help you. What do you need assistance with?

✅ Full response received
🔊 Shakti is speaking (audio generated)...
🎵 Received audio: 123456 bytes (base64)
✅ Response complete!
```

---

### Method 2: WebSocket Client (wscat)

Install wscat:
```bash
npm install -g wscat
```

Connect:
```bash
wscat -c "ws://localhost:8000/api/voice/stream?user_id=test_user"
```

Send messages:
```json
{"type":"text","text":"Hello Shakti"}
{"type":"text","text":"मुझे मदद चाहिए"}
{"type":"ping"}
{"type":"disconnect"}
```

---

### Method 3: Browser JavaScript Console

Open browser console and paste:
```javascript
const ws = new WebSocket('ws://localhost:8000/api/voice/stream?user_id=browser_test');

ws.onopen = () => {
    console.log('Connected to Shakti!');
};

ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    console.log('Received:', data);
};

// Send text message
ws.send(JSON.stringify({
    type: 'text',
    text: 'Hello, I need help'
}));

// Send emergency test
ws.send(JSON.stringify({
    type: 'text',
    text: 'Someone is following me, I am in danger'
}));

// Disconnect
ws.send(JSON.stringify({type: 'disconnect'}));
ws.close();
```

---

## 🔊 Test Text-to-Speech API

### Get Audio Response
```bash
curl "http://localhost:8000/api/voice/tts?text=Hello%20friend&voice_type=female" \
  --output test_audio.wav
```

Play the audio:
```bash
# On Windows
start test_audio.wav

# On macOS
open test_audio.wav

# On Linux
xdg-open test_audio.wav
```

### Test Hindi Voice
```bash
curl "http://localhost:8000/api/voice/tts?text=मुझे%20मदद%20चाहिए&voice_type=female" \
  --output hindi_audio.wav
```

### Test Marathi Voice
```bash
curl "http://localhost:8000/api/voice/tts?text=मला%20मदत%20हवी%20आहे&voice_type=female" \
  --output marathi_audio.wav
```

---

## 📊 Test Stats & History APIs

### Get Voice Call Statistics
```bash
curl "http://localhost:8000/api/voice/stats?user_id=test_user"
```

Expected response:
```json
{
  "user_id": "test_user",
  "total_calls": 5,
  "total_duration_seconds": 450.5,
  "average_call_duration_seconds": 90.1,
  "emergency_triggers": 1
}
```

### Get Call History
```bash
curl "http://localhost:8000/api/voice/history?user_id=test_user&limit=5"
```

Expected response:
```json
{
  "user_id": "test_user",
  "calls": [
    {
      "_id": "...",
      "session_id": "...",
      "start_time": "2026-08-02T10:30:00Z",
      "end_time": "2026-08-02T10:35:00Z",
      "duration_seconds": 300,
      "messages": [...],
      "emergency_triggered": false
    }
  ]
}
```

---

## 🚨 Test Emergency Detection

Send messages with threat keywords:

### English
```bash
wscat -c "ws://localhost:8000/api/voice/stream?user_id=test"
> {"type":"text","text":"Someone is trying to attack me"}
```

Expected response:
```json
{
  "type": "emergency_alert",
  "threat_phrase": "Someone is trying to attack me",
  "keywords": ["attack"],
  "confidence": 0.9,
  "action": "Call 112 immediately. Moving to public place recommended."
}
```

### Hindi
```
> {"type":"text","text":"कोई मुझे मारने की कोशिश कर रहा है"}
```

### Marathi
```
> {"type":"text","text":"मला धोका आहे"}
```

---

## 🌍 Test Multi-Language Conversation

### Test 1: Hinglish (Mixed)
```
User: "Main abhi market mein hoon aur koi follow kar raha hai"
Expected: AI responds in Hinglish
```

### Test 2: Pure Hindi
```
User: "मुझे कानूनी सलाह चाहिए"
Expected: AI responds in Hindi
```

### Test 3: Pure English
```
User: "What are my legal rights?"
Expected: AI responds in English
```

### Test 4: Marathi
```
User: "मला मदत हवी आहे"
Expected: AI responds in Marathi
```

---

## 📝 Test WebSocket Message Flow

### Complete Conversation Flow

```json
// 1. Connect
ws://localhost:8000/api/voice/stream?user_id=test123

// 2. Receive welcome
← {"type": "connected", "session_id": "...", "message": "Voice call connected"}

// 3. Send user message
→ {"type": "text", "text": "Hello"}

// 4. Receive AI thinking
← {"type": "ai_thinking"}

// 5. Receive streaming text chunks
← {"type": "ai_text_chunk", "text": "Hello! "}
← {"type": "ai_text_chunk", "text": "How can "}
← {"type": "ai_text_chunk", "text": "I help you?"}

// 6. Receive full transcript
← {"type": "transcript", "text": "Hello! How can I help you?", "role": "assistant"}

// 7. Receive audio start
← {"type": "ai_speaking_start"}

// 8. Receive audio data
← {"type": "audio", "data": "base64_audio_here", "format": "wav"}

// 9. Receive audio end
← {"type": "ai_speaking_end"}

// 10. Disconnect
→ {"type": "disconnect"}
```

---

## 🐛 Common Issues & Solutions

### Issue 1: WebSocket Connection Refused
```
Error: Connection refused at localhost:8000
```

**Solution:**
- Check if server is running: `uvicorn app.main:app --reload`
- Verify port 8000 is not in use
- Check firewall settings

---

### Issue 2: Empty Audio Response
```
{"type": "audio", "data": ""}
```

**Solution:**
- Verify `GROQ_API_KEY` in `.env`
- Check internet connection
- Install edge-tts: `pip install edge-tts`

---

### Issue 3: Speech-to-Text Not Working
```
{"type": "transcript", "text": "", "role": "user"}
```

**Solution:**
- Verify `GROQ_API_KEY` is valid
- Check audio format (WAV preferred)
- Ensure audio data is not empty
- Test with text mode first

---

### Issue 4: AI Not Responding
```
No response after "ai_thinking"
```

**Solution:**
- Check `GEMINI_API_KEY` or `GROQ_API_KEY`
- Verify internet connection
- Check server logs for errors
- Try with simpler prompts

---

### Issue 5: Emergency Detection Too Sensitive
```
False positives for emergency alerts
```

**Solution:**
- Increase `EMERGENCY_CONFIDENCE_THRESHOLD` in `.env` (default: 0.7)
- Adjust threat keywords in `.env`
- Review detection logic in `speech_service.py`

---

## 📊 Performance Benchmarks

### Expected Latencies

| Operation | Expected Time |
|-----------|--------------|
| WebSocket Connection | <100ms |
| Speech-to-Text (1s audio) | 300-500ms |
| AI Response Generation | 1-2s (streaming) |
| Text-to-Speech | 200-400ms |
| **Total Round Trip** | **2-3 seconds** |

### Test Performance
```python
import time
import asyncio
import websockets
import json

async def measure_latency():
    uri = "ws://localhost:8000/api/voice/stream?user_id=perf_test"
    
    async with websockets.connect(uri) as ws:
        await ws.recv()  # Welcome message
        
        start = time.time()
        
        await ws.send(json.dumps({"type": "text", "text": "Hello"}))
        
        while True:
            msg = await ws.recv()
            data = json.loads(msg)
            if data['type'] == 'ai_speaking_end':
                break
        
        end = time.time()
        
        print(f"Total latency: {(end - start):.2f} seconds")
        
        await ws.send(json.dumps({"type": "disconnect"}))

asyncio.run(measure_latency())
```

---

## 🔐 Security Testing

### Test Rate Limiting (To Be Implemented)
```bash
# Send 100 requests in 1 second
for i in {1..100}; do
  curl -s "http://localhost:8000/api/voice/tts?text=test" > /dev/null &
done
wait
```

### Test Authentication (To Be Implemented)
```bash
# Should fail without auth token
wscat -c "ws://localhost:8000/api/voice/stream"
```

---

## 📱 Test with Flutter Frontend

### Update Flutter Config
```dart
// lib/config/app_config.dart
static const String WS_URL = 'ws://localhost:8000/api/voice/stream';
```

### Run Flutter App
```bash
cd Shakti-Main
flutter run
```

### Test Voice Call Button
1. Open app
2. Tap "Call Shakti" button
3. Speak into microphone
4. Verify AI response audio plays
5. Check transcript display

---

## 🎯 Test Checklist

- [ ] Server starts without errors
- [ ] Health endpoint returns 200 OK
- [ ] WebSocket connects successfully
- [ ] Text messages work
- [ ] AI responds in correct language
- [ ] Audio generation works
- [ ] Emergency detection works
- [ ] Stats API returns data
- [ ] History API returns data
- [ ] TTS API returns audio
- [ ] Session saves to MongoDB
- [ ] Disconnect closes gracefully
- [ ] Performance is <3s round trip

---

## 📚 Additional Testing Tools

### Postman Collection
Import `shakti_voice_api.postman_collection.json` (to be created)

### Thunder Client (VS Code)
Add requests to `.vscode/thunder-tests`

### Insomnia
Import workspace from `insomnia_workspace.json`

---

**Happy Testing! 🚀**

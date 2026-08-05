# 🎤 Live Voice Chat with Shakti AI - Setup Guide

## 🌟 What is This?

**Real-time voice conversation with AI!**
- 🎤 Speak into microphone (Hindi/English/Marathi)
- 🤖 AI transcribes and understands
- 🔊 AI responds with voice
- 🚨 Emergency detection in real-time

---

## 🚀 Quick Setup

### Step 1: Install Dependencies

#### On Windows:
```bash
# Install PyAudio (microphone support)
pip install pipwin
pipwin install pyaudio

# Install other dependencies
pip install pydub websockets
```

#### On macOS:
```bash
# Install PyAudio
brew install portaudio
pip install pyaudio

# Install other dependencies
pip install pydub websockets
```

#### On Linux:
```bash
# Install PyAudio
sudo apt-get install python3-pyaudio portaudio19-dev
pip install pyaudio

# Install other dependencies
pip install pydub websockets
```

### Step 2: Install Audio Backend (for playback)

#### Windows:
```bash
# Download and install ffmpeg
# Visit: https://ffmpeg.org/download.html
# Or use chocolatey:
choco install ffmpeg
```

#### macOS:
```bash
brew install ffmpeg
```

#### Linux:
```bash
sudo apt-get install ffmpeg
```

### Step 3: Verify Microphone
```bash
# Check if microphone is detected
python -c "import pyaudio; p=pyaudio.PyAudio(); print(f'Devices: {p.get_device_count()}'); p.terminate()"
```

---

## 🎯 How to Use

### 1. Start Backend Server
```bash
cd shakti-backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 2. Run Live Voice Chat
```bash
# In a NEW terminal
cd shakti-backend
python live_voice_chat.py
```

### 3. Talk with AI!
```
1. Press ENTER to start recording
2. Speak for 5 seconds (Hindi/English/Marathi)
3. AI will transcribe and respond with voice
4. Type 'quit' to exit
```

---

## 🗣️ Example Conversations

### English:
```
You: "Hello, how are you?"
AI: "Hello! I'm doing great. How can I help you today?"
```

### Hindi:
```
You: "मुझे मदद चाहिए"
AI: "हाँ, मैं यहाँ हूँ। आपको किस तरह की मदद चाहिए?"
```

### Marathi:
```
You: "मला मदत हवी आहे"
AI: "नक्कीच! मी तुमची मदत करेन। काय हवं आहे?"
```

### Emergency:
```
You: "Someone is following me, I'm scared"
AI: 🚨 EMERGENCY DETECTED!
    "Please call 112 immediately. Move to a public place..."
```

---

## ⚙️ Configuration

### Change Recording Duration
Edit `live_voice_chat.py`:
```python
RECORD_SECONDS = 5  # Change to 3, 7, 10, etc.
```

### Change Audio Quality
```python
RATE = 16000  # Change to 44100 for better quality
CHANNELS = 1  # Change to 2 for stereo
```

---

## 🐛 Troubleshooting

### Issue 1: "No module named 'pyaudio'"
**Windows:**
```bash
pip install pipwin
pipwin install pyaudio
```

**macOS/Linux:**
```bash
# macOS
brew install portaudio
pip install pyaudio

# Linux
sudo apt-get install python3-pyaudio
```

---

### Issue 2: "No microphone found"
**Checks:**
1. Is microphone plugged in?
2. Is microphone enabled in Windows Sound Settings?
3. Try selecting default microphone in Control Panel

**Test microphone:**
```bash
python -c "import pyaudio; p=pyaudio.PyAudio(); print([p.get_device_info_by_index(i)['name'] for i in range(p.get_device_count())])"
```

---

### Issue 3: "Cannot play audio"
**Missing ffmpeg:**
```bash
# Windows
choco install ffmpeg

# macOS
brew install ffmpeg

# Linux
sudo apt-get install ffmpeg
```

**Verify ffmpeg:**
```bash
ffmpeg -version
```

---

### Issue 4: "Connection refused"
**Server not running:**
```bash
# Start server first
cd shakti-backend
uvicorn app.main:app --reload
```

**Check if server is up:**
```bash
curl http://localhost:8000/
```

---

### Issue 5: "Audio quality is poor"
**Increase sample rate:**
```python
# In live_voice_chat.py
RATE = 44100  # Better quality (from 16000)
```

**Use better microphone:**
- USB microphone
- Headset with mic
- External audio interface

---

### Issue 6: "Recording is too short/long"
**Adjust duration:**
```python
# In live_voice_chat.py
RECORD_SECONDS = 7  # Change from 5
```

---

### Issue 7: "AI doesn't understand"
**Speak clearly:**
- Speak slowly and clearly
- Reduce background noise
- Speak closer to microphone
- Try English first to test

**Check transcription:**
- Watch terminal output
- See what AI transcribed
- Repeat if incorrect

---

## 🎯 Features

### ✅ Real-Time Voice
- Speak naturally
- AI responds in same language
- Low latency (~2-3 seconds)

### ✅ Multi-Language
- Hindi: "मुझे मदद चाहिए"
- Marathi: "मला मदत हवी आहे"
- English: "I need help"
- Hinglish: "Yaar help karo"

### ✅ Emergency Detection
- Automatic threat detection
- Real-time alerts
- Safety guidance

### ✅ Natural Conversation
- Context aware
- Follow-up questions
- Empathetic responses

---

## 📊 System Requirements

### Minimum:
- Python 3.9+
- Microphone (any)
- Speakers/Headphones
- Internet connection
- 2GB RAM

### Recommended:
- Python 3.11+
- USB microphone
- Good quality headphones
- Fast internet (5+ Mbps)
- 4GB RAM

---

## 🔧 Advanced Settings

### Change Voice Gender
```python
# For male voice
# Backend automatically selects based on language
# Hindi: hi-IN-MadhurNeural (male)
# Marathi: mr-IN-ManoharNeural (male)
# English: en-IN-PrabhatNeural (male)
```

### Enable Continuous Recording
```python
# Modify live_voice_chat.py to record until silence detected
# Advanced: Use webrtcvad for voice activity detection
```

### Save Recordings
```python
# Add this after recording
with open(f"recording_{timestamp}.wav", "wb") as f:
    f.write(audio_bytes)
```

---

## 📝 Complete Dependency List

```bash
# Required
pip install pyaudio          # Microphone recording
pip install pydub            # Audio playback
pip install websockets       # WebSocket client

# Already in requirements.txt
fastapi
uvicorn
httpx
edge-tts
google-generativeai
```

---

## 🎊 Usage Tips

### For Best Results:
1. **Use headphones** - Prevents echo/feedback
2. **Quiet environment** - Less background noise
3. **Speak clearly** - Better transcription
4. **Close to mic** - Better audio quality
5. **Pause between** - Let AI finish speaking

### Language Mixing:
- ✅ "Hello, मुझे help चाहिए" (works!)
- ✅ Hinglish is fully supported
- ✅ Switch languages mid-conversation

### Emergency Testing:
- Say: "Someone is following me"
- Say: "I'm in danger"
- Say: "मुझे खतरा है"
- Watch for 🚨 alert

---

## 🚀 Quick Start Commands

```bash
# Terminal 1: Start Backend
cd shakti-backend
uvicorn app.main:app --reload

# Terminal 2: Start Voice Chat
cd shakti-backend
python live_voice_chat.py

# Start talking!
```

---

## 📞 Still Not Working?

### Debug Mode:
```bash
# Enable detailed logging
python live_voice_chat.py --debug
```

### Check Each Component:
```bash
# 1. Test microphone
python -c "import pyaudio; p=pyaudio.PyAudio(); print('OK')"

# 2. Test server
curl http://localhost:8000/

# 3. Test WebSocket (text mode)
python test_voice_websocket.py

# 4. Test TTS
curl "http://localhost:8000/api/voice/tts?text=test" -o test.wav
```

---

## 🌸 Ready to Talk!

**Everything set up?**
1. ✅ Dependencies installed
2. ✅ Microphone working
3. ✅ Server running
4. ✅ Run `python live_voice_chat.py`
5. 🎤 **START TALKING!**

---

**Have a conversation with Shakti AI in your own voice! 🚀**

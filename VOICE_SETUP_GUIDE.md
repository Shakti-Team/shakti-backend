# 🎙️ Gemini-Like Natural Voice Setup Guide

## 🎯 Problem Solved
Aapki application mein ab **Google Cloud Neural2 voices** integrate ho gaye hain - yeh wahi technology hai jo Gemini Voice Assistant use karta hai! Ab aapko bilkul natural, human-like Hindi voice milegi.

---

## 📋 Setup Steps (हिंदी में)

### Method 1: FREE Google Cloud Trial (Recommended - 12 महीने फ्री)

#### Step 1: Google Cloud Account बनाएं
1. https://console.cloud.google.com/ पर जाएं
2. "Get started for free" button click करें
3. Google account से sign in करें
4. Credit/Debit card details दें (₹300 टेस्ट के लिए लगेगा, कोई charge नहीं होगा)
5. ✅ **$300 Free Credit मिलेगा (12 months valid)**

#### Step 2: Text-to-Speech API Enable करें
```bash
# Google Cloud Console में जाएं
1. "APIs & Services" → "Library" open करें
2. Search करें: "Cloud Text-to-Speech API"
3. "ENABLE" button click करें
```

#### Step 3: Service Account बनाएं (API Key के लिए)
```bash
# Console में:
1. "IAM & Admin" → "Service Accounts" पर जाएं
2. "CREATE SERVICE ACCOUNT" click करें
3. Name दें: "shakti-tts-service"
4. Role select करें: "Cloud Text-to-Speech API User"
5. "DONE" click करें
6. अपने service account पर click करें
7. "KEYS" tab → "ADD KEY" → "Create new key"
8. JSON format select करें
9. File download होगी (e.g., shakti-tts-service-xxxxx.json)
```

#### Step 4: JSON Key File को अपने Project में रखें
```bash
# Windows Command Prompt में:
cd "d:\My Project\Shakti\shakti-backend"
mkdir credentials
move "C:\Users\YourName\Downloads\shakti-tts-service-xxxxx.json" "credentials\google-tts-key.json"
```

#### Step 5: Environment Variable सेट करें
**Windows PowerShell में:**
```powershell
# Permanent (हमेशा के लिए)
[System.Environment]::SetEnvironmentVariable("GOOGLE_APPLICATION_CREDENTIALS", "d:\My Project\Shakti\shakti-backend\credentials\google-tts-key.json", "User")

# Session के लिए (अभी के लिए)
$env:GOOGLE_APPLICATION_CREDENTIALS="d:\My Project\Shakti\shakti-backend\credentials\google-tts-key.json"
```

**या फिर `.env` file में add करें:**
```bash
GOOGLE_APPLICATION_CREDENTIALS=d:\My Project\Shakti\shakti-backend\credentials\google-tts-key.json
```

#### Step 6: Python Package Install करें
```bash
pip install google-cloud-texttospeech
```

#### Step 7: Test करें!
```bash
cd "d:\My Project\Shakti\shakti-backend"
python run.py
```

---

## 🎤 Available Premium Voices (Gemini Quality)

### Hindi (हिंदी) - Neural2 Voices
- **Female**: `hi-IN-Neural2-A` - बिल्कुल natural Indian female voice
- **Female**: `hi-IN-Neural2-D` - Soft, warm female voice
- **Male**: `hi-IN-Neural2-B` - Natural Indian male voice
- **Male**: `hi-IN-Neural2-C` - Deep male voice

### Marathi (मराठी) - WaveNet Voices
- **Female**: `mr-IN-Wavenet-A`
- **Male**: `mr-IN-Wavenet-B`

### English (Indian Accent)
- **Female**: `en-IN-Neural2-A`
- **Male**: `en-IN-Neural2-C`

---

## ✅ Verification

### Test करने के लिए:
```python
# Python में test करें
import asyncio
from app.services.voice_service import voice_service

async def test_voice():
    # Hindi test
    audio = await voice_service.text_to_speech(
        "नमस्ते, मैं शक्ति हूँ। आपकी सुरक्षा मेरी ज़िम्मेदारी है।",
        voice_type="female"
    )
    
    if audio and len(audio) > 1000:
        print("✅ Google Neural2 TTS working!")
        with open("test_output.wav", "wb") as f:
            f.write(audio)
        print("📁 Audio saved to test_output.wav")
    else:
        print("❌ TTS failed")

asyncio.run(test_voice())
```

---

## 💰 Pricing (बहुत सस्ता!)

### Free Tier (हर महीने FREE)
- **1 million characters/month FREE** (WaveNet voices)
- **4 million characters/month FREE** (Standard voices)

### Paid Tier (Free tier के बाद)
- **Neural2/WaveNet**: $16 per 1 million characters (~₹1,300)
- **Standard**: $4 per 1 million characters (~₹330)

**Example**: 
- 1 voice message = ~100 characters
- 1 million characters = 10,000 voice messages
- Cost = **0 rupees** (free tier में)

---

## 🔄 Current Voice Priority (Updated)

```
1. ✅ Google Cloud Neural2 TTS (BEST - Gemini-like quality)
2. 🔄 Microsoft Edge TTS (FREE fallback - Good quality)
3. 🔄 Groq TTS (Fast but English-only)
4. 🔄 ElevenLabs (Premium, expensive)
```

---

## 🐛 Troubleshooting

### Problem: "google-cloud-texttospeech not installed"
```bash
pip install google-cloud-texttospeech
```

### Problem: "GOOGLE_APPLICATION_CREDENTIALS not set"
```bash
# PowerShell में check करें:
echo $env:GOOGLE_APPLICATION_CREDENTIALS

# Set करें:
$env:GOOGLE_APPLICATION_CREDENTIALS="d:\My Project\Shakti\shakti-backend\credentials\google-tts-key.json"
```

### Problem: "Permission denied" error
- Service Account को "Cloud Text-to-Speech API User" role दें
- JSON key file fresh download करें

### Problem: Voice बहुत slow/fast है
```python
# voice_service.py में adjust करें:
audio_config = texttospeech.AudioConfig(
    speaking_rate=1.0,  # 0.5-2.0 range (1.0 = normal)
    pitch=0.0,  # -20 to 20 range (0 = normal)
)
```

---

## 🎯 Next Steps

1. ✅ Google Cloud account बनाएं (FREE $300 credit)
2. ✅ Text-to-Speech API enable करें
3. ✅ Service Account JSON key download करें
4. ✅ Environment variable set करें
5. ✅ Package install करें: `pip install google-cloud-texttospeech`
6. ✅ Application test करें

---

## 📞 Support

Agar koi problem aaye to mujhe batao, main help karunga! 🚀

**Happy Coding!** 💪

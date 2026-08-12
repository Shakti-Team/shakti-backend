# 🌸 Shakti Safety App Backend 🌸

## 📖 About
Shakti is a cutting-edge, AI-powered personal safety application built specifically for women. It utilizes modern technologies including real-time WebSockets, automatic threat detection, offline location tracking, and intelligent LLM-based emergency chatbots to ensure immediate response and seamless safety monitoring. This robust FastAPI backend manages the entire safety infrastructure, coordinating secure emergency contacts, community support, and AI-driven analysis.

## 🌟 Key Details & Features

Complete production-ready FastAPI backend with advanced features:
- ✅ **Real-time Live Location Tracking** - Global map tracking with offline "Last Known Location" persistence via WebSockets.
- ✅ **Real-time Voice Assistant** - WebSocket streaming with Hindi/Marathi/English support.
- ✅ **AI Chatbot** - Gemini & Groq LLaMA integration with safety-focused responses.
- ✅ **Emergency Contacts Sync** - Cloud-synced guardians and emergency contacts with offline availability.
- ✅ **Emergency Detection** - Automatic threat detection in voice/text conversations.
- ✅ **Multi-language Voice** - Speech-to-Text & Text-to-Speech in Indian languages.
- ✅ **Evidence Management** - Secure file uploads to Cloudflare R2.
- ✅ **Community Forum** - Discussion boards for safety tips.
- ✅ **Emergency Alerts** - SMS/Push notifications to trusted contacts.
- ✅ **Background Monitoring** - Continuous safety monitoring capabilities.

---

## 🚀 Quick Start

### 1. Prerequisites
```bash
Python 3.10+
MongoDB (local or MongoDB Atlas)
pip
```

### 2. Installation
```bash
# Clone and navigate
cd shakti-backend

# Copy environment template
cp .env.example .env

# Edit .env with your API keys
nano .env  # or use any text editor

# Create virtual environment
python -m venv venv

# Activate (Windows)
venv\Scripts\activate
# Activate (macOS/Linux)
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Run the Server
```bash
# Development mode (with auto-reload)
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Production mode
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
```

Server runs at: **http://localhost:8000**

### 4. Quick Test
```bash
# Check health
curl http://localhost:8000/

# Test voice assistant (WebSocket)
python test_voice_websocket.py

# Test TTS
curl "http://localhost:8000/api/voice/tts?text=Hello&voice_type=female" --output test.wav
```

---

## 🔑 Required API Keys

### 1. **Groq API Key** (Required - Free)
For Speech-to-Text, Text-to-Speech, and AI Chat:
1. Visit [Groq Console](https://console.groq.com/)
2. Sign up/Login
3. Go to API Keys section
4. Create new API key
5. Copy and add to `.env` as `GROQ_API_KEY`

**Models used:**
- `whisper-large-v3` - Speech recognition (Hindi/English/Marathi)
- `llama-3.3-70b-versatile` - AI chat
- `canopylabs/orpheus-v1-english` - Text-to-Speech

### 2. **Google Gemini API Key** (Required - Free)
For AI responses (fallback):
1. Visit [Google AI Studio](https://aistudio.google.com/)
2. Click "Get API Key"
3. Create API key in new/existing project
4. Copy and add to `.env` as `GEMINI_API_KEY`

### 3. **MongoDB** (Required)
**Option A - Local (Free):**
```bash
# Install MongoDB locally
# https://www.mongodb.com/try/download/community

# Run MongoDB
mongod

# Set in .env:
MONGODB_URI=mongodb://localhost:27017
```

**Option B - MongoDB Atlas (Free Cloud):**
1. Sign up at [MongoDB Atlas](https://www.mongodb.com/cloud/atlas)
2. Create free cluster (M0)
3. Create database user
4. Whitelist IP (0.0.0.0/0 for development)
5. Get connection string
6. Add to `.env` as `MONGODB_URI`

### 4. **ElevenLabs API Key** (Optional - Paid)
For premium voice quality:
1. Sign up at [ElevenLabs](https://elevenlabs.io/)
2. Go to Profile → API Keys
3. Copy API key
4. Add to `.env` as `ELEVENLABS_API_KEY`

**Note:** System works without ElevenLabs using free Edge TTS

### 5. **Cloudflare R2** (Optional - For Evidence Storage)
For secure file uploads:
1. Login to [Cloudflare Dashboard](https://dash.cloudflare.com/)
2. Go to R2 Object Storage
3. Create bucket (e.g., `shakti-evidence`)
4. Manage R2 API Tokens → Create Token
5. Copy Access Key ID, Secret Key, Endpoint URL
6. Add to `.env`

---

## 📡 API Endpoints

### 🎤 Voice Assistant (WebSocket)
**Main endpoint:** `ws://localhost:8000/api/voice/stream?user_id=<USER_ID>`

Real-time voice conversation with AI:
- Bidirectional audio streaming
- Automatic language detection (Hindi/Marathi/English/Hinglish)
- Emergency threat detection
- Conversation history tracking

**REST APIs:**
- `GET /api/voice/stats?user_id=<USER_ID>` - Get call statistics
- `GET /api/voice/history?user_id=<USER_ID>` - Get call history
- `GET /api/voice/tts?text=<TEXT>&voice_type=<TYPE>` - Text-to-Speech

### 💬 Chatbot
- `POST /api/chatbot/chat` - Send message to AI
- `GET /api/chatbot/history?user_id=<USER_ID>` - Get chat history

### 📁 Evidence Management
- `POST /api/evidence/upload` - Upload evidence (audio/video/image)
- `GET /api/evidence/list?user_id=<USER_ID>` - List user's evidence

### 🚨 Emergency Alerts
- `POST /api/alerts/trigger` - Trigger emergency alert

### 👥 Community Forum
- `POST /api/community/posts` - Create discussion post
- `GET /api/community/posts` - Get all posts
- `POST /api/community/posts/{id}/comment` - Add comment

### 📞 Agent Call
- `POST /api/agent-call/voice` - Emergency voice call

**Full Documentation:** http://localhost:8000/docs (Swagger UI)

---

## 🌍 Language Support

Voice assistant automatically detects and responds in:

| Language | Script | Example Input | Auto-Detected |
|----------|--------|---------------|---------------|
| English | Latin | "I need help" | ✅ |
| Hindi | Devanagari | "मुझे मदद चाहिए" | ✅ |
| Marathi | Devanagari | "मला मदत हवी आहे" | ✅ |
| Hinglish | Mixed | "Mujhe help chahiye yaar" | ✅ |

AI responds in the same language as user input!

---

## 🎯 Voice Assistant Features

### Real-Time Streaming
- **WebSocket bidirectional communication**
- **Low latency** (<2 seconds end-to-end)
- **Streaming AI responses** (text chunks)
- **Chunked audio playback**

### Emergency Detection
Automatically detects threats in conversations:
- **Keywords:** kill, attack, danger, help, bachao, maaro, madat, emergency
- **Confidence scoring:** Triggers alert if confidence > 70%
- **Real-time alerts:** Sent to client instantly
- **Action guidance:** "Call 112 immediately"

### Session Management
- **30-minute max call duration**
- **Conversation history** saved to MongoDB
- **Multi-session support**
- **Graceful disconnection**

### Performance
- Speech-to-Text: 300-500ms
- AI Response: 1-2s (streaming)
- Text-to-Speech: 200-400ms
- **Total round-trip: 2-3 seconds**

---

## 📁 Project Structure

```
shakti-backend/
├── app/
│   ├── routes/
│   │   ├── voice_stream.py      # 🎤 WebSocket voice streaming (NEW!)
│   │   ├── voice.py             # 🔊 Text-to-Speech API
│   │   ├── chatbot.py           # 💬 AI chatbot
│   │   ├── evidence.py          # 📁 File uploads
│   │   ├── alerts.py            # 🚨 Emergency alerts
│   │   ├── community.py         # 👥 Community forum
│   │   └── agent_call.py        # ☎️ Emergency calling
│   ├── services/
│   │   ├── speech_service.py    # 🎙️ STT + threat detection (NEW!)
│   │   ├── gemini_service.py    # 🧠 AI responses (Updated)
│   │   ├── voice_service.py     # 🔊 TTS multi-language
│   │   └── storage_service.py   # 💾 R2/local storage
│   ├── models/
│   │   ├── voice_call.py        # 📞 Voice session models (NEW!)
│   │   ├── chat.py              # 💬 Chat models
│   │   ├── evidence.py          # 📁 Evidence models
│   │   ├── user.py              # 👤 User models
│   │   └── community.py         # 👥 Community models
│   ├── config.py                # ⚙️ Configuration
│   ├── database.py              # 🗄️ MongoDB connection
│   └── main.py                  # 🚀 FastAPI application
├── tests/
│   └── test_integration.py      # 🧪 Integration tests
├── requirements.txt             # 📦 Python dependencies
├── .env.example                 # 🔐 Config template
├── Dockerfile                   # 🐳 Docker image
├── docker-compose.yml           # 🐳 Docker Compose
├── render.yaml                  # ☁️ Render.com deploy
├── README.md                    # 📖 This file
├── VOICE_ASSISTANT_README.md    # 🎤 Voice docs (NEW!)
├── API_TESTING_GUIDE.md         # 🧪 Testing guide (NEW!)
└── test_voice_websocket.py      # 🧪 Voice test script (NEW!)
```

---

## 🧪 Testing

### Run Voice Assistant Test
```bash
cd shakti-backend
python test_voice_websocket.py
```

This will:
- ✅ Connect to WebSocket
- ✅ Send test messages in multiple languages
- ✅ Receive AI responses
- ✅ Test emergency detection
- ✅ Verify audio generation

### 🎤 **Live Voice Chat (NEW!)**

**Talk to AI with your microphone!**

```bash
# Install dependencies (Windows)
install_live_voice.bat

# Or manually
pip install pipwin
pipwin install pyaudio
pip install pydub websockets

# Run live chat
python live_voice_chat.py
```

**Features:**
- 🎤 Speak into microphone (Hindi/English/Marathi)
- 🤖 AI transcribes and responds
- 🔊 Hear AI voice response
- 🚨 Real-time emergency detection

**See:** [LIVE_VOICE_CHAT_SETUP.md](shakti-backend/LIVE_VOICE_CHAT_SETUP.md) for detailed setup

### Manual WebSocket Testing
```bash
# Install wscat
npm install -g wscat

# Connect
wscat -c "ws://localhost:8000/api/voice/stream?user_id=test123"

# Send messages
{"type":"text","text":"Hello Shakti"}
{"type":"text","text":"मुझे मदद चाहिए"}
{"type":"text","text":"Someone is following me"}  # Emergency test
{"type":"disconnect"}
```

### Browser Console Test
```javascript
const ws = new WebSocket('ws://localhost:8000/api/voice/stream?user_id=browser_test');

ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    console.log('Received:', data);
};

ws.onopen = () => {
    ws.send(JSON.stringify({type: 'text', text: 'Hello'}));
};
```

**Full Testing Guide:** [API_TESTING_GUIDE.md](API_TESTING_GUIDE.md)

---

## 🐳 Docker Deployment

### Using Docker Compose (Recommended)
```bash
# Build and run (includes MongoDB)
docker-compose up --build -d

# View logs
docker-compose logs -f

# Stop
docker-compose down
```

### Manual Docker Build
```bash
# Build image
docker build -t shakti-backend .

# Run container
docker run -p 8000:8000 --env-file .env shakti-backend
```

---

## ☁️ Cloud Deployment

### Deploy to Render.com
1. Push code to GitHub
2. Login to [Render](https://render.com)
3. New → Web Service
4. Connect repository
5. Runtime: **Docker**
6. Add environment variables (from `.env.example`)
7. Deploy!

**OR use Blueprint:**
- Render detects `render.yaml` automatically
- Prompts for environment variables
- One-click deploy

### Deploy to Railway
1. Connect GitHub repository
2. Add environment variables
3. Auto-deploy on push

### Deploy to AWS/GCP/Azure
See `Dockerfile` for containerized deployment

---

## 🔧 Environment Configuration

### Complete `.env` Template

```bash
# AI Services (Required)
GEMINI_API_KEY=your_gemini_key_here
GROQ_API_KEY=your_groq_key_here

# Voice Models
GROQ_CHAT_MODEL=llama-3.3-70b-versatile
GROQ_TTS_MODEL=canopylabs/orpheus-v1-english
GROQ_TTS_VOICE_FEMALE=hannah
GROQ_TTS_VOICE_MALE=austin
GROQ_STT_MODEL=whisper-large-v3

# Database (Required)
MONGODB_URI=mongodb://localhost:27017
DB_NAME=shakti_db

# Voice Assistant Configuration
MAX_CALL_DURATION_SECONDS=1800
VOICE_CHUNK_SIZE=1024
WEBSOCKET_PING_INTERVAL=20
WEBSOCKET_TIMEOUT=300
THREAT_KEYWORDS=kill,murder,danger,attack,assault,help,bachao,maaro,madat,emergency
EMERGENCY_CONFIDENCE_THRESHOLD=0.7

# Optional Services
ELEVENLABS_API_KEY=your_elevenlabs_key
ELEVENLABS_VOICE_ID=21m00Tcm4TlvDq8ikWAM

# Cloudflare R2 (Optional)
R2_ACCESS_KEY_ID=your_r2_key
R2_SECRET_ACCESS_KEY=your_r2_secret
R2_ENDPOINT_URL=https://your_account.r2.cloudflarestorage.com
R2_BUCKET_NAME=shakti-evidence

# Server
HOST=0.0.0.0
PORT=8000
```

---

## 📊 Performance & Scalability

### Current Benchmarks
- **WebSocket Connection:** <100ms
- **Speech-to-Text:** 300-500ms (Groq Whisper)
- **AI Response:** 1-2s (streaming)
- **Text-to-Speech:** 200-400ms (Groq TTS)
- **Total Round-Trip:** 2-3 seconds

### Scalability Features for 1000+ Users 🚀
- ✅ **Multi-worker support** with uvicorn
- ✅ **Async/await** throughout for non-blocking I/O
- ✅ **WebSocket connection pooling**
- ✅ **MongoDB with proper indexing**
- ✅ **Horizontal scaling ready**
- ✅ **Stateless architecture**
- ✅ **Session management in database**
- ✅ **Production monitoring endpoints**
- ✅ **Health checks for load balancers**
- ✅ **Performance metrics tracking**
- ✅ **Error handling and logging**

### Production Configuration
The backend now includes production-ready settings:

1. **Development Mode** (default):
   ```bash
   python run.py
   # Runs with hot reload on single worker
   ```

2. **Production Mode** (1000+ users):
   ```bash
   # Set environment variable
   export ENVIRONMENT=production  # Linux/Mac
   set ENVIRONMENT=production     # Windows CMD
   
   # Run with auto-calculated workers
   python run.py
   # Automatically uses (CPU cores × 2 + 1) workers
   # Each worker can handle ~100 concurrent connections
   # Total capacity: ~1000+ users
   ```

3. **Manual Worker Control**:
   ```bash
   # Set custom worker count
   export WORKERS=4
   export ENVIRONMENT=production
   python run.py
   ```

### New Production Endpoints

**Health & Monitoring:**
- `GET /` - Root endpoint with API info
- `GET /health` - Comprehensive health check with component status
- `GET /api/info` - API information and features
- `GET /api/monitoring/metrics` - System metrics (CPU, memory, disk)
- `GET /api/monitoring/status` - Quick status check
- `GET /api/monitoring/ready` - Readiness probe for Kubernetes
- `GET /api/monitoring/liveness` - Liveness probe for Kubernetes

**Example Health Check Response:**
```json
{
  "status": "healthy",
  "timestamp": "2026-08-10T10:30:00.000000",
  "service": "Shakti Safety Backend",
  "version": "1.0.0",
  "components": {
    "database": "healthy",
    "gemini_ai": "configured",
    "groq_tts": "configured",
    "websocket": "operational"
  }
}
```

### Performance Monitoring
```bash
# Check system metrics
curl http://localhost:8000/api/monitoring/metrics

# Response includes:
# - Uptime
# - CPU usage
# - Memory usage
# - Disk usage
# - System health status
```

### Production Optimization Tips
1. ✅ Use Redis for session caching
2. ✅ Implement CDN for static assets
3. ✅ Enable HTTP/2
4. ✅ Use load balancer (Nginx/HAProxy)
5. ✅ Deploy in multiple regions
6. ✅ Monitor with Prometheus/Grafana
7. ✅ Set ENVIRONMENT=production
8. ✅ Configure optimal worker count
9. ✅ Enable access logging
10. ✅ Set up health check monitoring

---

## 🔐 Security Considerations

### Current Implementation
- ✅ CORS protection
- ✅ Input validation
- ✅ Environment variable secrets
- ✅ Secure WebSocket support
- ✅ MongoDB connection encryption

### Production Checklist
- [ ] Implement JWT authentication
- [ ] Add API rate limiting
- [ ] Enable HTTPS/WSS only
- [ ] Set up WAF (Web Application Firewall)
- [ ] Implement request logging
- [ ] Add intrusion detection
- [ ] Enable encryption at rest
- [ ] Regular security audits
- [ ] API key rotation policy

---

## 🐛 Troubleshooting

### Common Issues

**1. ModuleNotFoundError**
```bash
pip install -r requirements.txt
```

**2. MongoDB Connection Failed**
```bash
# Start local MongoDB
mongod

# OR use MongoDB Atlas
# Update MONGODB_URI in .env
```

**3. WebSocket Connection Refused**
```bash
# Verify server is running
curl http://localhost:8000/

# Check port 8000 availability
netstat -an | findstr :8000
```

**4. Groq API Error**
```bash
# Verify API key
echo $GROQ_API_KEY

# Check API quota
# Visit https://console.groq.com
```

**5. Audio Not Playing**
```bash
# Check TTS endpoint
curl "http://localhost:8000/api/voice/tts?text=test" -o test.wav

# Verify audio file
file test.wav
```

---

## 📚 Documentation

- **📖 Main README:** This file
- **🎤 Voice Assistant Guide:** [VOICE_ASSISTANT_README.md](VOICE_ASSISTANT_README.md)
- **🧪 API Testing Guide:** [API_TESTING_GUIDE.md](API_TESTING_GUIDE.md)
- **🔧 Swagger UI:** http://localhost:8000/docs
- **📄 ReDoc:** http://localhost:8000/redoc

---

## 🤝 Contributing

We welcome contributions! Please:
1. Fork the repository
2. Create feature branch (`git checkout -b feature/amazing-feature`)
3. Commit changes (`git commit -m 'Add amazing feature'`)
4. Push to branch (`git push origin feature/amazing-feature`)
5. Open Pull Request

---

## 📄 License

This project is built for women's safety and education purposes.

---

## 🙏 Acknowledgments

- **Google Gemini** - AI conversation intelligence
- **Groq** - Ultra-fast Speech-to-Text, TTS, and LLM
- **Microsoft Edge TTS** - Free neural voices
- **FastAPI** - Modern Python web framework
- **MongoDB** - Flexible database
- **Cloudflare R2** - Secure object storage

---

## 📞 Support

For issues or questions:
1. Check documentation files
2. Review [API_TESTING_GUIDE.md](API_TESTING_GUIDE.md)
3. Enable debug logging: `--log-level debug`
4. Check server logs
5. Open GitHub issue

---

## 🌟 Features Summary

| Feature | Status | Description |
|---------|--------|-------------|
| Voice WebSocket Streaming | ✅ Ready | Real-time bidirectional voice |
| Multi-language Support | ✅ Ready | Hindi, Marathi, English, Hinglish |
| Emergency Detection | ✅ Ready | Automatic threat keyword detection |
| AI Chatbot | ✅ Ready | Safety-focused conversational AI |
| Speech-to-Text | ✅ Ready | Groq Whisper (fast & accurate) |
| Text-to-Speech | ✅ Ready | Groq TTS + Edge TTS fallback |
| Evidence Management | ✅ Ready | Secure file uploads (R2/local) |
| Community Forum | ✅ Ready | Discussion posts and comments |
| Emergency Alerts | ✅ Ready | SMS/Push notifications |
| Background Monitoring | ✅ Ready | Continuous safety monitoring |
| MongoDB Integration | ✅ Ready | Persistent data storage |
| Docker Support | ✅ Ready | Containerized deployment |
| Cloud Deployment | ✅ Ready | Render/Railway/AWS ready |

---

## ℹ️ About
Shakti is an AI-powered safety platform designed to provide immediate assistance and evidence gathering for women in distress, leveraging real-time voice analysis and cloud-native infrastructure.

**🌸 Built with love for women's safety 🌸**

**Version:** 2.0.0 (with Voice Assistant)  
**Last Updated:** August 2, 2026  
**Maintained by:** Shakti Safety Team
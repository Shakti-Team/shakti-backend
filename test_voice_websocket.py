"""
Simple WebSocket Voice Assistant Test Script
Tests text-based conversation (no audio recording needed)
"""
import asyncio
import websockets
import json

async def test_voice_assistant():
    """Test the voice assistant WebSocket endpoint"""
    
    # Connect to WebSocket
    uri = "ws://localhost:8000/api/voice/stream?user_id=test_user_123"
    
    print("🎤 Connecting to Shakti Voice Assistant...")
    print(f"URI: {uri}\n")
    
    try:
        async with websockets.connect(uri) as websocket:
            # Receive welcome message
            welcome = await websocket.recv()
            welcome_data = json.loads(welcome)
            print(f"✅ {welcome_data}")
            print(f"Session ID: {welcome_data.get('session_id')}\n")
            
            # Test conversations in different languages
            test_messages = [
                "Hello, I need help",
                "मुझे मदद चाहिए",
                "What should I do in emergency?",
                "कोई मुझे फॉलो कर रहा है"
            ]
            
            for i, message in enumerate(test_messages, 1):
                print(f"\n{'='*60}")
                print(f"Test {i}: User says: '{message}'")
                print('='*60)
                
                # Send text message
                await websocket.send(json.dumps({
                    "type": "text",
                    "text": message
                }))
                
                # Collect AI response
                full_response = ""
                
                while True:
                    response = await websocket.recv()
                    data = json.loads(response)
                    
                    msg_type = data.get('type')
                    
                    if msg_type == 'ai_thinking':
                        print("🤔 Shakti is thinking...")
                    
                    elif msg_type == 'ai_text_chunk':
                        chunk_text = data.get('text', '')
                        full_response += chunk_text
                        print(chunk_text, end='', flush=True)
                    
                    elif msg_type == 'transcript':
                        if data.get('role') == 'assistant':
                            print(f"\n\n✅ Full response received")
                    
                    elif msg_type == 'ai_speaking_start':
                        print("\n🔊 Shakti is speaking (audio generated)...")
                    
                    elif msg_type == 'audio':
                        audio_data = data.get('data', '')
                        print(f"🎵 Received audio: {len(audio_data)} bytes (base64)")
                    
                    elif msg_type == 'ai_speaking_end':
                        print("✅ Response complete!\n")
                        break
                    
                    elif msg_type == 'emergency_alert':
                        print(f"\n🚨 EMERGENCY DETECTED!")
                        print(f"   Threat: {data.get('threat_phrase')}")
                        print(f"   Keywords: {data.get('keywords')}")
                        print(f"   Confidence: {data.get('confidence')}")
                        print(f"   Action: {data.get('action')}\n")
                    
                    elif msg_type == 'error':
                        print(f"❌ Error: {data.get('message')}")
                        break
                
                # Small delay between messages
                await asyncio.sleep(1)
            
            print(f"\n{'='*60}")
            print("✅ All tests completed successfully!")
            print('='*60)
            
            # Disconnect
            await websocket.send(json.dumps({"type": "disconnect"}))
            print("\n👋 Disconnected from voice assistant\n")
            
    except websockets.exceptions.WebSocketException as e:
        print(f"❌ WebSocket error: {e}")
        print("\n💡 Make sure the server is running:")
        print("   cd shakti-backend")
        print("   uvicorn app.main:app --reload\n")
    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    print("\n" + "="*60)
    print("🌸 Shakti Voice Assistant Test 🌸")
    print("="*60 + "\n")
    
    asyncio.run(test_voice_assistant())

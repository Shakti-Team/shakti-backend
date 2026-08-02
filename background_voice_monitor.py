import os
import sys
import time
import httpx

# Threat detection keywords (English, Hinglish, Hindi, Marathi keywords)
THREAT_KEYWORDS = [
    "kill", "murder", "danger", "attack", "assault", "abduct", "kidnap",
    "bachao", "save me", "help me", "don't touch", "dont touch", "chodo",
    "maaro", "threat", "emergency", "vachva", "madat", "darr"
]

SERVER_URL = "http://127.0.0.1:8000/api/alerts/trigger"

def trigger_safety_alert(phrase: str):
    print("\n" + "="*60)
    print(f"🚨🚨 THREAT PHRASE DETECTED: '{phrase}' 🚨🚨")
    print("Sending alert payload to Shakti Backend...")
    print("="*60 + "\n")
    try:
        response = httpx.post(SERVER_URL, json={"phrase": phrase}, timeout=5.0)
        if response.status_code == 200:
            print("Successfully triggered app alert! 🛡️")
        else:
            print(f"Server responded with error ({response.status_code}): {response.text}")
    except Exception as e:
        print(f"Error connecting to backend server: {e}")

def run_simulation_mode():
    print("\n" + "*"*80)
    print("💡 SIMULATION MODE: Type danger words to trigger a safety alert simulator.")
    print("Examples: 'kill', 'attack', 'help me', 'danger'")
    print("Type 'exit' to quit.")
    print("*"*80 + "\n")
    
    while True:
        try:
            user_input = input("Speak (type trigger word): ").strip()
            if not user_input:
                continue
            if user_input.lower() == "exit":
                print("Exiting simulator...")
                break
            
            # Check if input contains any keyword
            matched = [word for word in THREAT_KEYWORDS if word in user_input.lower()]
            if matched:
                trigger_safety_alert(user_input)
            else:
                print(f"Heard: '{user_input}' (No threat words detected.)")
        except KeyboardInterrupt:
            break
        except Exception as e:
            print("Simulator error:", e)

def run_microphone_mode(sr):
    print("\n" + "*"*80)
    print("🎙️ MICROPHONE MODE ACTIVE: Listening to background audio...")
    print("Say danger words like 'I will kill you', 'danger', or 'help me' to test.")
    print("Press CTRL+C to stop.")
    print("*"*80 + "\n")

    r = sr.Recognizer()
    mic = sr.Microphone()

    # Adjust for ambient noise
    with mic as source:
        print("Adjusting for ambient noise... Please wait.")
        r.adjust_for_ambient_noise(source, duration=2)
        print("Listening started...")

    while True:
        try:
            with mic as source:
                audio = r.listen(source, phrase_time_limit=4)
            
            print("Processing audio...")
            try:
                # Recognize speech using Google Web Speech API (free, no key needed)
                text = r.recognize_google(audio).strip()
                print(f"Heard: \"{text}\"")
                
                matched = [word for word in THREAT_KEYWORDS if word in text.lower()]
                if matched:
                    trigger_safety_alert(text)
            except sr.UnknownValueError:
                # Speech was unintelligible
                pass
            except sr.RequestError as e:
                print(f"Could not request results from Speech Recognition service: {e}")
                
        except KeyboardInterrupt:
            print("\nStopping background monitor...")
            break
        except Exception as e:
            print(f"Error in speech loop: {e}")
            time.sleep(1)

def main():
    print("🌸 Shakti Safety Companion - Background Voice Monitor 🌸")
    
    # Try importing SpeechRecognition and PyAudio
    speech_recognition_available = False
    sr = None
    try:
        import speech_recognition as sr
        # Test if microphone can be accessed
        import pyaudio
        p = pyaudio.PyAudio()
        p.get_default_input_device_info()
        p.terminate()
        speech_recognition_available = True
    except ImportError:
        print("\n[INFO] 'speech_recognition' or 'pyaudio' python package not found.")
        print("To run with real microphone support, please install them:")
        print("  pip install SpeechRecognition pyaudio")
    except Exception as e:
        print(f"\n[INFO] Microphone hardware or pyaudio driver not ready: {e}")
        print("Ensure microphone is enabled in your OS settings.")
        
    if speech_recognition_available:
        run_microphone_mode(sr)
    else:
        run_simulation_mode()

if __name__ == "__main__":
    main()

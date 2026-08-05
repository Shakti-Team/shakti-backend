"""
Quick Setup Checker for Shakti Voice Assistant
Verifies all configurations and dependencies
"""
import sys
import os

# Color codes
GREEN = '\033[92m'
RED = '\033[91m'
YELLOW = '\033[93m'
BLUE = '\033[94m'
RESET = '\033[0m'

def check_python_version():
    """Check if Python version is 3.9+"""
    version = sys.version_info
    if version.major >= 3 and version.minor >= 9:
        print(f"{GREEN}✓{RESET} Python {version.major}.{version.minor}.{version.micro}")
        return True
    else:
        print(f"{RED}✗{RESET} Python {version.major}.{version.minor}.{version.micro} (Need 3.9+)")
        return False

def check_dependencies():
    """Check if all required packages are installed"""
    required = [
        'fastapi',
        'uvicorn',
        'motor',
        'pymongo',
        'pydantic',
        'google.generativeai',
        'httpx',
        'websockets',
        'edge_tts',
        'dotenv'
    ]
    
    missing = []
    for package in required:
        try:
            if package == 'google.generativeai':
                __import__('google.generativeai')
            elif package == 'dotenv':
                __import__('dotenv')
            elif package == 'edge_tts':
                __import__('edge_tts')
            else:
                __import__(package)
            print(f"{GREEN}✓{RESET} {package}")
        except ImportError:
            print(f"{RED}✗{RESET} {package} (missing)")
            missing.append(package)
    
    if missing:
        print(f"\n{YELLOW}Install missing packages:{RESET}")
        print(f"   pip install {' '.join(missing)}")
        return False
    return True

def check_env_file():
    """Check if .env file exists and has required keys"""
    if not os.path.exists('.env'):
        print(f"{RED}✗{RESET} .env file not found")
        print(f"{YELLOW}  Create it:{RESET} cp .env.example .env")
        return False
    
    print(f"{GREEN}✓{RESET} .env file exists")
    
    # Load and check keys
    try:
        from dotenv import load_dotenv
        load_dotenv()
        
        required_keys = {
            'GROQ_API_KEY': 'Groq API (STT, TTS, LLM)',
            'GEMINI_API_KEY': 'Gemini API (AI Chat)',
            'MONGODB_URI': 'MongoDB Connection'
        }
        
        missing_keys = []
        for key, description in required_keys.items():
            value = os.getenv(key)
            if value and value.strip() and 'your_' not in value.lower():
                print(f"{GREEN}✓{RESET} {key} configured")
            else:
                print(f"{RED}✗{RESET} {key} not configured - {description}")
                missing_keys.append(key)
        
        if missing_keys:
            print(f"\n{YELLOW}Configure these in .env:{RESET}")
            for key in missing_keys:
                print(f"   {key}=your_key_here")
            return False
        
        return True
    except Exception as e:
        print(f"{RED}✗{RESET} Error reading .env: {e}")
        return False

def check_server_running():
    """Check if server is running"""
    try:
        import httpx
        import asyncio
        
        async def check():
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.get('http://localhost:8000/', timeout=2.0)
                    if response.status_code == 200:
                        print(f"{GREEN}✓{RESET} Server is running on http://localhost:8000")
                        data = response.json()
                        print(f"  - Status: {data.get('status')}")
                        print(f"  - Gemini: {'✓' if data.get('gemini_api_active') else '✗'}")
                        print(f"  - Groq TTS: {'✓' if data.get('groq_tts_active') else '✗'}")
                        return True
            except:
                pass
            return False
        
        if asyncio.run(check()):
            return True
        else:
            print(f"{YELLOW}⚠{RESET} Server not running")
            print(f"{YELLOW}  Start it:{RESET} uvicorn app.main:app --reload")
            return False
    except ImportError:
        print(f"{YELLOW}⚠{RESET} Cannot check server (httpx not installed)")
        return None

def check_edge_tts():
    """Check if Edge TTS is available"""
    try:
        import edge_tts
        print(f"{GREEN}✓{RESET} Edge TTS available (best for Indian languages)")
        return True
    except ImportError:
        print(f"{YELLOW}⚠{RESET} Edge TTS not installed")
        print(f"{YELLOW}  Install it:{RESET} pip install edge-tts")
        return False

def main():
    print(f"\n{BLUE}{'='*70}{RESET}")
    print(f"{BLUE}🔍 Shakti Voice Assistant - Setup Checker{RESET}")
    print(f"{BLUE}{'='*70}{RESET}\n")
    
    checks = []
    
    print(f"{BLUE}1. Python Version:{RESET}")
    checks.append(check_python_version())
    
    print(f"\n{BLUE}2. Required Dependencies:{RESET}")
    checks.append(check_dependencies())
    
    print(f"\n{BLUE}3. Environment Configuration:{RESET}")
    checks.append(check_env_file())
    
    print(f"\n{BLUE}4. Optional Dependencies:{RESET}")
    check_edge_tts()  # Optional, don't add to checks
    
    print(f"\n{BLUE}5. Server Status:{RESET}")
    server_check = check_server_running()
    if server_check is not None:
        checks.append(server_check)
    
    print(f"\n{BLUE}{'='*70}{RESET}")
    
    if all(checks):
        print(f"{GREEN}✅ All checks passed! You're ready to go!{RESET}")
        print(f"\n{YELLOW}Next steps:{RESET}")
        print("   1. Start server (if not running):")
        print("      uvicorn app.main:app --reload")
        print("   2. Test voice assistant:")
        print("      python test_voice_websocket.py")
        print("   3. Open API docs:")
        print("      http://localhost:8000/docs")
    else:
        print(f"{RED}❌ Some checks failed. Fix the issues above.{RESET}")
        print(f"\n{YELLOW}Quick fixes:{RESET}")
        print("   1. Install dependencies:")
        print("      pip install -r requirements.txt")
        print("   2. Configure .env:")
        print("      cp .env.example .env")
        print("      # Edit .env and add your API keys")
        print("   3. Start MongoDB (if needed):")
        print("      mongod")
    
    print(f"{BLUE}{'='*70}{RESET}\n")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n{YELLOW}Check interrupted{RESET}\n")
        sys.exit(0)

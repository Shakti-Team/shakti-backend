"""
🔑 Google Cloud Credentials Setup Helper
Yeh script JSON credentials content se file create karega
"""
import json
import os

def create_credentials_file():
    """
    Google Cloud Service Account JSON content se credentials file banao
    """
    print("=" * 70)
    print("🔑 GOOGLE CLOUD TEXT-TO-SPEECH CREDENTIALS SETUP")
    print("=" * 70)
    
    print("\n📋 Instructions:")
    print("1. Google Cloud Console mein jao: https://console.cloud.google.com/")
    print("2. 'IAM & Admin' → 'Service Accounts' open karo")
    print("3. Apna service account select karo")
    print("4. 'KEYS' tab mein jao")
    print("5. 'ADD KEY' → 'Create new key' → JSON format select karo")
    print("6. File download hogi")
    print("\n" + "=" * 70)
    
    choice = input("\n❓ Aapke paas JSON file hai? (y/n): ").strip().lower()
    
    if choice == 'y':
        # JSON file path input
        print("\n📂 JSON file ka FULL PATH enter karo:")
        print("   Example: C:\\Users\\YourName\\Downloads\\shakti-key.json")
        json_path = input("\n👉 Path: ").strip().strip('"')
        
        if os.path.exists(json_path):
            # Create credentials directory
            cred_dir = "credentials"
            if not os.path.exists(cred_dir):
                os.makedirs(cred_dir)
                print(f"\n✅ Created directory: {cred_dir}")
            
            # Copy file to credentials folder
            import shutil
            dest_path = os.path.join(cred_dir, "google-tts-key.json")
            shutil.copy2(json_path, dest_path)
            
            print(f"\n✅ Credentials file copied to: {dest_path}")
            
            # Update .env file
            update_env_file(dest_path)
            
            print("\n🎉 Setup Complete!")
            print("\n▶️  Test karne ke liye run karo: python test_voice.py")
            
        else:
            print(f"\n❌ Error: File nahi mili: {json_path}")
            print("   Path check karo aur phir se try karo")
    
    elif choice == 'n':
        print("\n" + "=" * 70)
        print("📥 JSON FILE KAISE DOWNLOAD KAREIN:")
        print("=" * 70)
        print("\n1. Google Cloud Console open karo:")
        print("   🔗 https://console.cloud.google.com/")
        print("\n2. Left menu mein 'IAM & Admin' → 'Service Accounts' click karo")
        print("\n3. Service Account list mein:")
        print("   - Agar service account hai: Usko select karo")
        print("   - Agar nahi hai: 'CREATE SERVICE ACCOUNT' click karo")
        print("\n4. Service Account create karne ke steps:")
        print("   a) Name: 'shakti-tts-service'")
        print("   b) Role: 'Cloud Text-to-Speech User'")
        print("   c) 'CREATE AND CONTINUE' click karo")
        print("   d) 'DONE' click karo")
        print("\n5. Apne service account ko click karo")
        print("\n6. 'KEYS' tab mein jao")
        print("\n7. 'ADD KEY' → 'Create new key' click karo")
        print("\n8. 'JSON' select karo aur 'CREATE' click karo")
        print("\n9. File automatically download hogi!")
        print("\n10. Download hone ke baad is script ko phir se run karo")
        print("\n" + "=" * 70)
        
    else:
        print("\n❌ Invalid choice. 'y' ya 'n' enter karo.")

def update_env_file(json_path):
    """Add GOOGLE_APPLICATION_CREDENTIALS to .env file"""
    env_path = ".env"
    
    # Get absolute path
    abs_path = os.path.abspath(json_path)
    env_line = f"GOOGLE_APPLICATION_CREDENTIALS={abs_path}\n"
    
    # Read existing .env
    if os.path.exists(env_path):
        with open(env_path, 'r') as f:
            lines = f.readlines()
        
        # Check if already exists
        found = False
        for i, line in enumerate(lines):
            if line.startswith("GOOGLE_APPLICATION_CREDENTIALS"):
                lines[i] = env_line
                found = True
                break
        
        if not found:
            lines.append("\n# Google Cloud Text-to-Speech\n")
            lines.append(env_line)
        
        # Write back
        with open(env_path, 'w') as f:
            f.writelines(lines)
        
        print(f"\n✅ Updated .env file with credentials path")
    else:
        # Create new .env
        with open(env_path, 'a') as f:
            f.write("\n# Google Cloud Text-to-Speech\n")
            f.write(env_line)
        print(f"\n✅ Created .env file with credentials")

def check_api_enabled():
    """Guide to check if Text-to-Speech API is enabled"""
    print("\n" + "=" * 70)
    print("✅ TEXT-TO-SPEECH API ENABLE KARNE KE STEPS:")
    print("=" * 70)
    print("\n1. Google Cloud Console mein jao:")
    print("   🔗 https://console.cloud.google.com/")
    print("\n2. Top search bar mein 'Text-to-Speech API' search karo")
    print("\n3. 'Cloud Text-to-Speech API' result ko click karo")
    print("\n4. Agar 'ENABLE' button dikhe to click karo")
    print("   Agar 'API enabled' dikhe to already enabled hai ✅")
    print("\n5. Done! API ready hai use karne ke liye")
    print("\n" + "=" * 70)

if __name__ == "__main__":
    print("\n🎙️ GOOGLE CLOUD TTS SETUP WIZARD\n")
    
    # Check if credentials already exist
    if os.path.exists("credentials/google-tts-key.json"):
        print("⚠️  Credentials file already exists!")
        print(f"   Location: {os.path.abspath('credentials/google-tts-key.json')}")
        choice = input("\n❓ Overwrite karein? (y/n): ").strip().lower()
        if choice != 'y':
            print("\n✅ Existing credentials ko use karega")
            exit(0)
    
    create_credentials_file()
    
    print("\n" + "=" * 70)
    api_check = input("\n❓ Text-to-Speech API enable karne ke steps chahiye? (y/n): ").strip().lower()
    if api_check == 'y':
        check_api_enabled()
    
    print("\n" + "=" * 70)
    print("🎯 NEXT STEPS:")
    print("=" * 70)
    print("\n1. ✅ JSON credentials file setup complete")
    print("2. ✅ .env file updated")
    print("3. ▶️  Test karo: python test_voice.py")
    print("4. 📖 Full guide: VOICE_SETUP_GUIDE.md")
    print("\n" + "=" * 70 + "\n")

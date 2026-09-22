import os
import sys
import io
import asyncio
from typing import Optional

# Set UTF-8 encoding for Windows console
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# Import Shakti Content Moderation Engine
from app.services.content_moderation_service import content_moderator


async def test_image(image_path: str):
    image_path = image_path.strip().strip("'\"")
    
    if not os.path.exists(image_path):
        print(f"\n❌ Error: File not found at path: {image_path}\n")
        return

    ext = os.path.splitext(image_path)[1].lower()
    mime_map = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }
    mime_type = mime_map.get(ext, "image/jpeg")

    print(f"\n" + "═" * 70)
    print(f"🔍 SCANNING IMAGE: {os.path.basename(image_path)}")
    print(f"📁 Full Path    : {image_path}")
    print(f"📦 Mime Type    : {mime_type}")
    print("═" * 70)

    try:
        with open(image_path, "rb") as f:
            image_bytes = f.read()

        print(f"📊 Image Size   : {len(image_bytes) / 1024:.1f} KB")
        print("🤖 Running AI Vision Moderation Engine (Gemini Flash)...")

        result = await content_moderator.moderate_image_bytes(image_bytes, mime_type)

        is_safe = result.get("safe", True)
        action = result.get("action", "allow")
        violation_type = result.get("violation_type", "none")
        reason = result.get("reason", "No details provided")
        severity = result.get("severity", "none")

        print("\n" + "─" * 70)
        if not is_safe or action == "block":
            print("🚨 VERDICT       : 🔴 BLOCKED (Nudity / NSFW / Sexual Content Detected)")
            print(f"⚠️ Violation Type: {violation_type.upper()}")
            print(f"⚡ Severity      : {severity.upper()}")
            print(f"🛑 Reason        : {reason}")
            print("─" * 70)
            print("❌ This image will be REJECTED instantly and cannot be uploaded to Shakti App.\n")
        else:
            print("🛡️ VERDICT       : 🟢 SAFE & APPROVED")
            print(f"✅ Reason        : {reason}")
            print("─" * 70)
            print("✔️ This image is SAFE for Shakti Community Feed.\n")

    except Exception as e:
        print(f"\n❌ Error while scanning image: {e}\n")


async def main():
    print("""
╔══════════════════════════════════════════════════════════════════════╗
║        🛡️ SHAKTI AI VISION NUDITY & NSFW MODERATION TESTER          ║
╚══════════════════════════════════════════════════════════════════════╝
    """)

    if len(sys.argv) > 1:
        # Image passed via CLI argument
        target_path = sys.argv[1]
        await test_image(target_path)
    else:
        # Interactive prompt
        while True:
            target_path = input("👉 Enter / Drag & Drop image file path (or 'exit' to quit): ").strip()
            if target_path.lower() in ["exit", "quit", "q"]:
                print("👋 Exiting tester. Stay safe!")
                break
            if not target_path:
                continue
            await test_image(target_path)


if __name__ == "__main__":
    asyncio.run(main())

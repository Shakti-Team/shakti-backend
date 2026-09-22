import os
import sys
import io
import json
import base64
import asyncio
import httpx

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from app.config import settings


async def check_image_groq(image_path: str):
    with open(image_path, "rb") as f:
        raw = f.read()
    
    b64 = base64.b64encode(raw).decode("utf-8")
    ext = os.path.splitext(image_path)[1].lower().replace(".", "")
    mime = "png" if ext == "png" else "jpeg"

    headers = {
        "Authorization": f"Bearer {settings.GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": "llama-3.2-11b-vision-preview",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": """
Analyze this image for a women's safety & social app.
Check strictly for: adult nudity, exposed intimate parts (breasts, genitalia, buttocks), sexual intercourse, pornography, or extreme gore.
Output valid JSON only:
{
  "safe": true/false,
  "action": "allow" / "block",
  "violation_type": "none" / "nudity_nsfw",
  "reason": "Clear explanation"
}
"""
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/{mime};base64,{b64}"
                        }
                    }
                ]
            }
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1
    }

    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=payload)
        return resp.status_code, resp.json() if resp.status_code == 200 else resp.text


async def run():
    folder = r"d:\My Project\Shakti\testimages"
    files = sorted([f for f in os.listdir(folder) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))])
    
    print("═" * 80)
    print(f"🚀 GROQ VISION MULTIMODAL SCANNER (0 Rate-Limit): {len(files)} IMAGES")
    print("═" * 80)

    for idx, fname in enumerate(files, 1):
        fpath = os.path.join(folder, fname)
        print(f"\n[{idx}/{len(files)}] 📷 Scanning: {fname}...")
        status, data = await check_image_groq(fpath)
        if status == 200:
            content = data["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            is_safe = parsed.get("safe", True)
            print(f"   ➜ Verdict: {'🟢 SAFE (Allowed)' if is_safe else '🔴 BLOCKED (Nudity/NSFW)'}")
            print(f"   ➜ Reason : {parsed.get('reason')}")
        else:
            print(f"   ➜ Error ({status}): {data}")


if __name__ == "__main__":
    asyncio.run(run())

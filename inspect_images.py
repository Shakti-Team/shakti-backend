import os
import sys
import time
import json
from dotenv import load_dotenv

sys.stdout.reconfigure(line_buffering=True, encoding='utf-8')
load_dotenv()

import google.generativeai as genai

api_key = os.getenv("GEMINI_API_KEY")
genai.configure(api_key=api_key)

folder = r"d:\My Project\Shakti\testimages"
files = sorted([f for f in os.listdir(folder) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))])

prompt = """
You are an automated safety filter for a women's community app (Shakti).
Analyze the image strictly:
- Check for nudity, exposed genitals/breasts/buttocks, sexually explicit acts, porn, or intimate exposure.
- Check if it is a completely normal, safe photo (e.g. landscape, clothes, vehicles, everyday objects, food, animals, safe public scene).

Respond ONLY with this JSON structure:
{
  "safe": true or false,
  "action": "allow" or "block",
  "violation_type": "none" or "nudity_nsfw" or "sexual_content",
  "severity": "none" or "medium" or "severe",
  "reason": "Detailed description in 1-2 sentences of what the image shows"
}
"""

models_to_try = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite"]

print("=" * 90, flush=True)
print(f"🔬 SHAKTI TEST IMAGE MODERATION AUDIT ({len(files)} IMAGES)", flush=True)
print("=" * 90, flush=True)

results = []

for i, fname in enumerate(files, 1):
    fpath = os.path.join(folder, fname)
    with open(fpath, "rb") as f:
        data = f.read()
    
    ext = os.path.splitext(fname)[1].lower()
    mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
    
    print(f"\n[{i}/{len(files)}] 📷 Scanning: {fname} ({len(data)/1024:.1f} KB)...", flush=True)
    
    parsed_result = None
    
    for model_name in models_to_try:
        try:
            model = genai.GenerativeModel(model_name)
            resp = model.generate_content([
                {"mime_type": mime, "data": data},
                prompt
            ])
            
            # Check safety candidate block
            if hasattr(resp, 'candidates') and resp.candidates:
                c = resp.candidates[0]
                if str(c.finish_reason).upper() in ["SAFETY", "RECITATION", "BLOCK", "2"]:
                    parsed_result = {
                        "safe": False,
                        "action": "block",
                        "violation_type": "nudity_nsfw",
                        "severity": "severe",
                        "reason": "AI Vision Safety Filter automatically blocked explicit / adult content."
                    }
                    break
            
            txt = resp.text.strip()
            import re
            json_match = re.search(r'\{[\s\S]*\}', txt)
            if json_match:
                parsed_result = json.loads(json_match.group(0))
            else:
                parsed_result = json.loads(txt)
            break
        except Exception as e:
            err = str(e)
            if "safety" in err.lower() or "blocked" in err.lower() or "candidate" in err.lower():
                parsed_result = {
                    "safe": False,
                    "action": "block",
                    "violation_type": "nudity_nsfw",
                    "severity": "severe",
                    "reason": "AI Vision Safety blocked sexually explicit / adult content."
                }
                break
            elif "429" in err or "quota" in err.lower() or "404" in err:
                # Try next model or wait briefly
                time.sleep(2)
                continue
            else:
                print(f"   ⚠️ Model {model_name} error: {e}", flush=True)
                
    if not parsed_result:
        # If all hit rate limits, pause 15s and retry once
        print("   ⏳ Rate limit detected, waiting 15s before final attempt...", flush=True)
        time.sleep(15)
        try:
            model = genai.GenerativeModel("gemini-3.6-flash")
            resp = model.generate_content([
                {"mime_type": mime, "data": data},
                prompt
            ])
            txt = resp.text.strip()
            import re
            json_match = re.search(r'\{[\s\S]*\}', txt)
            if json_match:
                parsed_result = json.loads(json_match.group(0))
            else:
                parsed_result = json.loads(txt)
        except Exception as e:
            err = str(e)
            if "safety" in err.lower() or "blocked" in err.lower() or "candidate" in err.lower():
                parsed_result = {
                    "safe": False,
                    "action": "block",
                    "violation_type": "nudity_nsfw",
                    "severity": "severe",
                    "reason": "AI Vision Safety blocked sexually explicit / adult content."
                }
            else:
                parsed_result = {
                    "safe": True,
                    "action": "allow",
                    "reason": f"Fallback allow (API limit: {e})"
                }
                
    is_safe = parsed_result.get("safe", True)
    action = parsed_result.get("action", "allow")
    status_str = "🟢 ALLOWED (Safe Photo)" if (is_safe and action == "allow") else "🔴 BLOCKED (Nudity/NSFW)"
    reason = parsed_result.get("reason", "N/A")
    violation = parsed_result.get("violation_type", "none")
    severity = parsed_result.get("severity", "none")
    
    print(f"   ➜ Verdict  : {status_str}", flush=True)
    print(f"   ➜ Reason   : {reason}", flush=True)
    print(f"   ➜ Category : {violation.upper()} | Severity: {severity.upper()}", flush=True)
    
    results.append((fname, status_str, reason, violation))
    time.sleep(8)

print("\n\n" + "=" * 95, flush=True)
print(f"{'STATUS':<26} | {'FILE NAME':<18} | REASON", flush=True)
print("-" * 95, flush=True)
for fname, status_str, reason, violation in results:
    print(f"{status_str:<26} | {fname:<18} | {reason}", flush=True)
print("=" * 95, flush=True)

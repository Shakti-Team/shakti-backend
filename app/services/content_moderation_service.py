import re
import json
import logging
import asyncio
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime
import google.generativeai as genai
from app.config import settings

logger = logging.getLogger(__name__)

# ── 1. Comprehensive Multilingual Profanity & Slang Blocklist ──
# Hindi, Marathi, English, and Romanized Hinglish/Marathish slurs & explicit terms
BLOCKED_PATTERNS = [
    # English explicit / sexual / hate
    r"\b(nude|nudes|nudity|porn|pornography|xxx|blowjob|handjob|gangbang|dildo|vagina|penis|pussy|dick|cock|boobs|tits|orgasm|rape|rapist|slut|whore|bitch|bastard|pedophile|incest)\b",
    
    # Hindi (Devanagari)
    r"(रंडी|भोसड़ी|भोसडी|चूतिया|चूत|लौड़ा|लौडा|गांड|झांट|मादरचोद|बहनचोद|भाड़वे|भडवा|रांड|चुदाई|मुठ|सेक्स|नंगा|नंगी|हवस|हवसी)",
    
    # Marathi (Devanagari)
    r"(झावल्या|झावला|झवाड्या|रांड|बोकांडी|भिकारचोट|लवड्या|लवडे|चुत्या|आईघाल्या|बोंबल|नायटा|येडझव्या|गांडू|रांडेच्या|आईचा)",
    
    # Hinglish & Marathish (Roman transliteration)
    r"\b(chutiya|choot|bhosadi|bhosdike|bhosdi|madarchod|mc|bc|behenchod|bhenchod|lauda|loda|gaand|gand|gandu|jhaant|randi|raand|bhadwa|chudai|chodo|chut|jhavlya|zhavlya|aighalya|yedzhavya|bhikarchot|lavdya|lawadya|sex|sax|tharki|nangi|nanga|suhaagraat)\b"
]

_COMPILED_PATTERNS = [re.compile(p, re.IGNORECASE | re.UNICODE) for p in BLOCKED_PATTERNS]


def _safe_parse_json(text: str) -> Optional[Dict[str, Any]]:
    """Safely extracts JSON object from LLM response even with markdown wrappers."""
    if not text:
        return None
    cleaned = text.strip()
    match = re.search(r'\{[\s\S]*\}', cleaned)
    if match:
        try:
            return json.loads(match.group(0))
        except Exception:
            pass
    try:
        return json.loads(cleaned)
    except Exception:
        return None


class ContentModerationService:
    """
    Intelligent Multilingual & Multimodal Content Moderation Engine
    Supports: Hindi, Marathi (Devanagari & Roman), English, and Hinglish.
    Protects Shakti Community against: Nudity, Harassment, Eve-teasing, Vulgarity & Multi-account Abuse.
    """

    def __init__(self):
        self.api_key = settings.GEMINI_API_KEY
        self.initialized = False
        if self.api_key:
            try:
                genai.configure(api_key=self.api_key)
                self.initialized = True
                logger.info("🛡️ ContentModerationService initialized with Gemini AI.")
            except Exception as e:
                logger.error(f"Failed to configure Gemini for moderation: {e}")

    def fast_keyword_check(self, text: str) -> Optional[str]:
        """
        Instant (0ms) Regex blocklist check across Hindi, Marathi, English.
        Returns the matched trigger word or None if clean.
        """
        if not text:
            return None
        
        for pattern in _COMPILED_PATTERNS:
            match = pattern.search(text)
            if match:
                return match.group(0)
        return None

    async def moderate_text_ai(self, text: str) -> Dict[str, Any]:
        """
        AI Contextual Multilingual Text Moderation using Groq/Gemini (Hindi, Marathi, English).
        Catches disguised harassment, sexual advances, abusive slurs, and threats.
        """
        if not text or len(text.strip()) == 0:
            return {"safe": True, "action": "allow", "confidence": 1.0}

        # 1. First fast regex check (0ms)
        keyword_hit = self.fast_keyword_check(text)
        if keyword_hit:
            return {
                "safe": False,
                "action": "block",
                "violation_type": "explicit_language",
                "severity": "severe",
                "reason": f"Explicit or vulgar language detected ('{keyword_hit}'). Violates community safety guidelines.",
                "confidence": 0.99,
            }

        # 2. PRIORITY 1: Ultra-Fast Groq (~180ms Response)
        try:
            from app.services.groq_service import groq_service
            groq_prompt = f"""
Analyze this text for a community safety app. Detect: adult/sexual advances, eve-teasing, harassment, threats, vulgar Hindi/Marathi/English slang.
Text: "{text}"

Respond ONLY with valid JSON:
{{"safe": true, "action": "allow", "violation_type": "none", "severity": "none", "is_sensitive": false, "reason": "Safe"}}
If violation:
{{"safe": false, "action": "block", "violation_type": "explicit_language", "severity": "severe", "is_sensitive": true, "reason": "Violation explanation"}}
"""
            groq_raw = await asyncio.wait_for(
                groq_service.generate_fast_reply(
                    prompt=groq_prompt,
                    system_prompt="You are a strict JSON content moderation safety engine. Output valid JSON only.",
                    max_tokens=120,
                    temperature=0.1
                ),
                timeout=1.8
            )
            parsed = _safe_parse_json(groq_raw)
            if parsed:
                return parsed
        except Exception as e:
            logger.debug(f"Groq fast moderation fallback: {e}")

        # 3. PRIORITY 2: Gemini Multilingual Context Analysis
        if not self.initialized:
            return {"safe": True, "action": "allow", "confidence": 0.85}

        prompt = f"""
You are the Shakti Women & Community Safety Content Guardian.
Analyze the following text posted by a user in a local community safety app.
The text can be in English, Hindi (Devanagari or Hinglish), or Marathi (Devanagari or Marathish).

TEXT TO ANALYZE:
\"\"\"{text}\"\"\"

Check for:
1. Adult / Sexual advances, vulgarity, eve-teasing, solicitations, obscene content.
2. Harassment, threats, stalking, non-consensual personal info sharing (doxxing).
3. Hate speech, extreme toxicity, derogatory abuse in Marathi, Hindi, or English.

Respond ONLY with a JSON object:
{{
  "safe": true,
  "action": "allow",
  "violation_type": "none",
  "severity": "none",
  "is_sensitive": false,
  "reason": "Short explanation in English"
}}
If violation:
{{
  "safe": false,
  "action": "block",
  "violation_type": "sexual_harassment" or "explicit_language" or "threat_violence" or "hate_speech",
  "severity": "severe",
  "is_sensitive": true,
  "reason": "Reason for violation"
}}
"""
        try:
            models_to_try = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-flash-latest"]
            response = None
            for m_name in models_to_try:
                try:
                    model = genai.GenerativeModel(model_name=m_name)
                    response = await asyncio.wait_for(
                        asyncio.to_thread(model.generate_content, prompt),
                        timeout=5.0
                    )
                    if response:
                        break
                except Exception as me:
                    if "404" in str(me) or "not found" in str(me).lower() or "429" in str(me):
                        continue
                    raise me

            if response:
                parsed = _safe_parse_json(response.text)
                if parsed:
                    return parsed
            return {"safe": True, "action": "allow"}
        except Exception as e:
            err_str = str(e).lower()
            if "safety" in err_str or "blocked" in err_str or "sexual" in err_str:
                return {
                    "safe": False,
                    "action": "block",
                    "violation_type": "explicit_language",
                    "severity": "severe",
                    "reason": "Content triggered AI safety filters for explicit/sexual toxicity."
                }
            logger.warning(f"Gemini text moderation fallback: {e}")
            return {"safe": True, "action": "allow", "confidence": 0.8}

    async def moderate_image_bytes(self, image_bytes: bytes, mime_type: str = "image/jpeg") -> Dict[str, Any]:
        """
        AI Vision Moderation on raw/compressed image bytes in-memory.
        Detects Nudity, NSFW, Pornography, Sex Acts, or Gore.
        """
        if not image_bytes or not self.initialized:
            return {"safe": True, "action": "allow"}

        prompt = """
Analyze this uploaded image for a women's safety & community social app.
Check strictly for:
1. Adult nudity, exposed genitals, breasts, buttocks, sexual intercourse, penetration, blowjob, pornographic scenes, or sex acts.
2. Sexually suggestive poses, exposed private areas, or intimate exposure.
3. Gore, graphic wounds, or severe blood violence.

Respond ONLY with valid JSON without markdown code blocks:
{
  "safe": true,
  "action": "allow",
  "violation_type": "none",
  "severity": "none",
  "is_sensitive": false,
  "reason": "Safe image"
}
If Nudity / Sexual / NSFW content detected:
{
  "safe": false,
  "action": "block",
  "violation_type": "nudity_nsfw",
  "severity": "severe",
  "is_sensitive": true,
  "reason": "Nudity or sexually explicit adult content detected"
}
"""
        try:
            models_to_try = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-flash-latest"]
            response = None
            contents = [
                {"mime_type": mime_type, "data": image_bytes},
                prompt
            ]
            
            for m_name in models_to_try:
                try:
                    model = genai.GenerativeModel(model_name=m_name)
                    response = await asyncio.wait_for(
                        asyncio.to_thread(model.generate_content, contents),
                        timeout=8.0
                    )
                    if response:
                        break
                except Exception as me:
                    if "404" in str(me) or "not found" in str(me).lower() or "429" in str(me):
                        continue
                    raise me

            if not response:
                return {"safe": True, "action": "allow"}

            # 1. Check if Gemini Safety Filter blocked the candidate
            if hasattr(response, 'candidates') and response.candidates:
                cand = response.candidates[0]
                if str(cand.finish_reason).upper() in ["SAFETY", "RECITATION", "BLOCK"]:
                    return {
                        "safe": False,
                        "action": "block",
                        "violation_type": "nudity_nsfw",
                        "severity": "severe",
                        "reason": "Explicit adult / sexual content detected by Gemini Vision safety shield."
                    }

            # 2. Parse response text
            raw_text = response.text if hasattr(response, 'text') else ""
            parsed = _safe_parse_json(raw_text)
            if parsed:
                return parsed

            # If response contains explicit keywords
            if any(w in raw_text.lower() for w in ["nudity", "sexual", "genitalia", "intercourse", "nsfw", "porn", "exposed", "erotic"]):
                return {
                    "safe": False,
                    "action": "block",
                    "violation_type": "nudity_nsfw",
                    "severity": "severe",
                    "reason": "Sexually explicit media detected."
                }

            return {"safe": True, "action": "allow"}
        except Exception as e:
            err_str = str(e).lower()
            if "safety" in err_str or "blocked" in err_str or "candidate" in err_str or "sex" in err_str:
                return {
                    "safe": False,
                    "action": "block",
                    "violation_type": "nudity_nsfw",
                    "severity": "severe",
                    "reason": "Explicit adult/sexual content blocked by AI Vision safety filters."
                }
            logger.warning(f"Image bytes moderation fallback: {e}")
            return {"safe": True, "action": "allow"}

    async def moderate_image_ai(self, image_url_or_base64: str) -> Dict[str, Any]:
        """
        AI Vision Moderation on URL: Downloads bytes and verifies.
        """
        if not image_url_or_base64 or not self.initialized:
            return {"safe": True, "action": "allow"}

        if "assets/" in image_url_or_base64 or "default" in image_url_or_base64:
            return {"safe": True, "action": "allow"}

        try:
            import httpx
            if image_url_or_base64.startswith("http"):
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.get(image_url_or_base64)
                    if resp.status_code == 200:
                        image_data = resp.content
                        mime_type = resp.headers.get("content-type", "image/jpeg")
                        return await self.moderate_image_bytes(image_data, mime_type)
            return {"safe": True, "action": "allow"}
        except Exception as e:
            logger.warning(f"Image URL moderation fallback: {e}")
            return {"safe": True, "action": "allow"}

            model = genai.GenerativeModel(
                model_name="gemini-flash-latest",
                generation_config={"response_mime_type": "application/json"}
            )
            
            contents = [
                {"mime_type": mime_type, "data": image_data},
                prompt
            ]
            
            response = await asyncio.wait_for(
                asyncio.to_thread(model.generate_content, contents),
                timeout=2.5
            )
            result = json.loads(response.text.strip())
            return result
        except Exception as e:
            logger.warning(f"Image moderation fast fallback: {e}")
            return {"safe": True, "action": "allow"}

    async def moderate_submission(
        self,
        text: str,
        image_urls: Optional[List[str]] = None
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Ultra-Fast Multi-Threaded Submission Check (Text + Media Parallelized).
        0ms regex fast-path + concurrent image scan.
        """
        # 1. 0ms Ultra-Fast Keyword Check
        keyword_hit = self.fast_keyword_check(text)
        if keyword_hit:
            meta = {
                "safe": False,
                "action": "block",
                "violation_type": "explicit_language",
                "severity": "severe",
                "reason": f"Explicit or vulgar language detected ('{keyword_hit}'). Violates community safety guidelines.",
            }
            return False, f"⚠️ Post rejected: {meta['reason']}", meta

        # 2. Parallelize Text AI + Image AI Checks with asyncio.gather
        tasks = [self.moderate_text_ai(text)]
        valid_imgs = [u for u in (image_urls or []) if u and not u.startswith("assets/")][:2]
        
        for img_url in valid_imgs:
            tasks.append(self.moderate_image_ai(img_url))

        # Execute everything concurrently
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Check text result
        text_result = results[0] if isinstance(results[0], dict) else {"safe": True, "action": "allow"}
        if not text_result.get("safe", True) or text_result.get("action") == "block":
            reason = text_result.get("reason", "Inappropriate language or harassment detected.")
            return False, f"⚠️ Post rejected: {reason}", text_result

        # Check image results
        for img_res in results[1:]:
            if isinstance(img_res, dict):
                if not img_res.get("safe", True) or img_res.get("action") == "block":
                    reason = img_res.get("reason", "Inappropriate or NSFW media detected.")
                    return False, f"⚠️ Media rejected: {reason}", img_res

        return True, "Content approved", text_result


# Singleton Instance
content_moderator = ContentModerationService()

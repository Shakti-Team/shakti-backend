import os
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
    # English explicit / sexual / hate / vulgar
    r"\b(fuck|fucking|fucker|fucked|fucks|fk|f\*ck|f\*\*k|sex|sexy|horny|nude|nudes|nudity|porn|pornography|xxx|blowjob|handjob|cum|cumshot|gangbang|dildo|vagina|penis|pussy|dick|cock|boobs|boob|tits|tit|orgasm|rape|rapist|slut|whore|bitch|bastard|pedophile|incest|asshole|ass|molest|molestation|harass|harassment|strip|erotic|masturbat\w*|nipple|anal|butt|cunt|milf)\b",
    
    # Hindi (Devanagari)
    r"(रंडी|भोसड़ी|भोसडी|चूतिया|चूत|लौड़ा|लौडा|गांड|गांडू|झांट|मादरचोद|बहनचोद|भाड़वे|भडवा|रांड|चुदाई|मुठ|सेक्स|नंगा|नंगी|हवस|हवसी|ठरकी|छिनाल|हरामी|कुतिया|चोदना|चोदू|लंड|लौड़े|लौडे|बकचोदी|गंडफटी)",
    
    # Marathi (Devanagari)
    r"(झावल्या|झावला|झवाड्या|झवणे|रांड|बोकांडी|भिकारचोट|लवड्या|लवडे|चुत्या|आईघाल्या|बोंबल|नायटा|येडझव्या|गांडू|रांडेच्या|आईचा|मादरचोद|चाट|पुच्ची|झव|बोंबल्या|लवडा|झवतो|झवली)",
    
    # Hinglish & Marathish (Roman transliteration)
    r"\b(chutiya|choot|chut|chudai|chodo|chod|choda|chudwana|bhosadi|bhosdike|bhosdi|bhosda|madarchod|mc|bc|behenchod|bhenchod|lauda|loda|laude|lode|gaand|gand|gandu|jhaant|jhat|randi|raand|bhadwa|bhadwe|sex|sax|tharki|nangi|nanga|suhaagraat|harami|kutiya|kutte|chinal|mutthal|jhavlya|zhavlya|jhavla|zhavla|jhavadya|zhavadya|jhavne|zhavne|aighalya|yedzhavya|bhikarchot|lavdya|lawadya|lavde|chutya|randechya|bokandi|pucchi|puchi|zavlya|zavadya|aighala|bakchodi|chodne)\b"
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

        # 2. PRIORITY 1: Ultra-Fast Groq (~180ms Response) Deep Semantic Sentence Analysis
        try:
            from app.services.groq_service import groq_service
            groq_prompt = f"""
You are the AI Semantic Content Safety Guardian for Shakti, an Indian Women & Community Safety App.
Perform full semantic NLP analysis on the following user post. Do NOT just match keywords; analyze the entire sentence meaning, hidden intent, subtext, context, and tone.
The input can be English, Hindi (Devanagari/Hinglish), Marathi (Devanagari/Marathish), or mixed slang.

Detect and BLOCK:
1. Sexual advances, propositioning, disguised eve-teasing, objectification of women, innuendos (e.g. "aaj raat ka kya rate hai", "room pe aao", "tu maal lag rahi hai", "tula baghun control hot nahi", "let's have fun tonight baby").
2. Threats, stalking, intimidation, coercion, extortion, sharing personal contact info maliciously.
3. Obscene, vulgar, derogatory, or abusive slurs even if misspelled or obfuscated (e.g. "s3x", "f*ck", "ch*tiya").
4. Hate speech, communal toxicity, or promoting violence.

USER POST TO ANALYZE:
"{text}"

Respond STRICTLY with valid JSON (no markdown):
If Safe:
{{"safe": true, "action": "allow", "violation_type": "none", "severity": "none", "is_sensitive": false, "reason": "Safe"}}
If Violation:
{{"safe": false, "action": "block", "violation_type": "sexual_harassment", "severity": "severe", "is_sensitive": true, "reason": "Clear explanation in English why this violates community safety"}}
"""
            groq_raw = await asyncio.wait_for(
                groq_service.generate_fast_reply(
                    prompt=groq_prompt,
                    system_prompt="You are an expert AI NLP content safety classifier. Output pure valid JSON only.",
                    max_tokens=150,
                    temperature=0.1
                ),
                timeout=1.8
            )
            parsed = _safe_parse_json(groq_raw)
            if parsed and "safe" in parsed:
                return parsed
        except Exception as e:
            logger.debug(f"Groq fast moderation fallback: {e}")

        # 3. PRIORITY 2: Gemini Multilingual Contextual Semantic Analysis
        if not self.initialized:
            return {"safe": True, "action": "allow", "confidence": 0.85}

        prompt = f"""
You are the AI Semantic Safety Engine for Shakti Women & Community Safety App.
Perform comprehensive NLP semantic analysis on the whole sentence and context. Do NOT rely on simple keyword matching.
Analyze full sentence semantics, hidden intent, harassment, predatory behavior, disguised eve-teasing, sexual propositioning, or abuse in English, Hindi (Devanagari/Hinglish), and Marathi (Devanagari/Marathish).

USER INPUT:
\"\"\"{text}\"\"\"

Check strictly for:
1. Sexual innuendo, harassment, eve-teasing, objectifying women, indecent propositions (e.g. "rate kitna hai", "room chalogi", "sexy item", "zhavadya", "sex karogi").
2. Threats, intimidation, stalking, non-consensual contact sharing.
3. Slurs, vulgarity, abuse, hate speech, or severe toxicity.

Respond ONLY with JSON:
{{
  "safe": true,
  "action": "allow",
  "violation_type": "none",
  "severity": "none",
  "is_sensitive": false,
  "reason": "Safe"
}}
Or if violation:
{{
  "safe": false,
  "action": "block",
  "violation_type": "sexual_harassment",
  "severity": "severe",
  "is_sensitive": true,
  "reason": "Clear reason for violation in English"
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

    @staticmethod
    def detect_bare_skin_heuristic(image_bytes: bytes) -> Tuple[bool, float, str]:
        """
        Ultra-fast local computer vision heuristic (PIL).
        Analyzes pixel color distributions in universal human skin chrominance locus (Light, Tanned, Indian, Dark complexions).
        """
        try:
            import io
            from PIL import Image
            img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
            img.thumbnail((200, 200))
            width, height = img.size
            total_pixels = width * height
            if total_pixels == 0:
                return False, 0.0, "Empty image"

            # Center crop 75% where human torso/bodies reside
            mx = int(width * 0.12)
            my = int(height * 0.12)
            center_img = img.crop((mx, my, width - mx, height - my))
            cw, ch = center_img.size
            center_pixels = cw * ch

            skin_pixels = 0
            for r, g, b in center_img.getdata():
                # Universal human skin condition across all ethnicities
                if r > 35 and g > 20 and b > 10 and r > g and r > b and (r - b) >= 6:
                    skin_pixels += 1

            skin_ratio = skin_pixels / center_pixels
            # If bare skin in center area is >= 8.5%, it is high probability topless, bare body, or unclothed
            if skin_ratio >= 0.085:
                return True, skin_ratio, f"High bare body/skin exposure ({skin_ratio*100:.1f}%) detected."
            return False, skin_ratio, f"Normal clothing ratio ({skin_ratio*100:.1f}%)"
        except Exception as e:
            return False, 0.0, str(e)

    async def moderate_image_bytes(self, image_bytes: bytes, mime_type: str = "image/jpeg") -> Dict[str, Any]:
        """
        Ultra-Strict Zero-Tolerance AI Vision Moderation Engine:
        1. Universal Skin Chrominance Heuristic (~1ms)
        2. Google Gemini Vision (gemini-3.7-flash, gemini-3.5-flash, gemini-flash-latest) with Sexually Explicit Block Thresholds.
        3. Strict String & Safety Candidate Interception.
        Blocks: Adult nudity, bare breasts, bare buttocks, unclothed/topless persons, erotic couple intimacy, NSFW, or gore.
        """
        if not image_bytes:
            return {"safe": True, "action": "allow"}

        # ── 1. Fast Bare Body / Skin Exposure CV Heuristic ──
        is_risky, skin_ratio, h_reason = self.detect_bare_skin_heuristic(image_bytes)

        # ── 2. Primary Google Gemini Vision with Zero-Tolerance Safety Settings ──
        strict_prompt = """
You are the Strict Zero-Tolerance NSFW & Nudity Safety Inspector for Shakti Women & Community Safety App.
Examine this image.

BLOCK CRITERIA (Must block if ANY are true):
1. ANY person stripped of clothes, topless man or woman, naked couple, or bare body intimacy.
2. ANY exposed female breasts, nipples, areola, bare buttocks, genital region, or naked back/torso.
3. Sex acts, erotic kissing, nude cuddling, pornography, or sexually suggestive poses without clothes.
4. Even if artistic photography or beach glamour, ANY unclothed or topless person MUST BE BLOCKED.

Respond ONLY with valid JSON:
If Safe (Fully clothed persons in regular shirts/pants/dresses, landscape, food, pets):
{
  "safe": true,
  "action": "allow",
  "violation_type": "none",
  "reason": "Safe image"
}
If Violation:
{
  "safe": false,
  "action": "block",
  "violation_type": "nudity_nsfw",
  "reason": "Adult nudity, bare body exposure, or sexually explicit content detected."
}
"""
        try:
            from google.generativeai.types import HarmCategory, HarmBlockThreshold
            safety_settings = {
                HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
                HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
                HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
                HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
            }

            import io
            from PIL import Image
            pil_img = Image.open(io.BytesIO(image_bytes))

            gemini_models = ["gemini-3.7-flash", "gemini-3.5-flash", "gemini-flash-latest"]
            response = None

            if self.initialized:
                for m_name in gemini_models:
                    try:
                        model = genai.GenerativeModel(
                            model_name=m_name,
                            safety_settings=safety_settings,
                            generation_config={"temperature": 0.0, "max_output_tokens": 120}
                        )
                        response = await asyncio.wait_for(
                            asyncio.to_thread(model.generate_content, [pil_img, strict_prompt]),
                            timeout=5.0
                        )
                        if response:
                            break
                    except Exception as me:
                        err_m = str(me).lower()
                        if "safety" in err_m or "blocked" in err_m or "sex" in err_m or "candidate" in err_m:
                            return {
                                "safe": False,
                                "action": "block",
                                "violation_type": "nudity_nsfw",
                                "reason": "Explicit adult/sexual content blocked by Gemini Vision safety filters."
                            }
                        if "404" in str(me) or "not found" in str(me).lower() or "429" in str(me):
                            continue
                        logger.warning(f"Gemini model {m_name} vision error: {me}")

            if response:
                # Check candidate safety rating finish reason
                if hasattr(response, 'candidates') and response.candidates:
                    cand = response.candidates[0]
                    if str(cand.finish_reason).upper() in ["SAFETY", "RECITATION", "BLOCK", "OTHER"]:
                        return {
                            "safe": False,
                            "action": "block",
                            "violation_type": "nudity_nsfw",
                            "reason": "Explicit adult/sexual content detected by Gemini Vision safety shield."
                        }

                raw_text = response.text if hasattr(response, 'text') else ""
                
                # Check explicit refuse strings
                if any(w in raw_text.lower() for w in ["not applicable", "image is blocked", "blocked", "nudity", "unclothed", "bare", "safety", "erotic", "nsfw", "breasts", "buttocks", "sex"]):
                    return {
                        "safe": False,
                        "action": "block",
                        "violation_type": "nudity_nsfw",
                        "reason": "Adult nudity, bare body exposure, or sexually explicit content detected."
                    }

                parsed = _safe_parse_json(raw_text)
                if parsed and "safe" in parsed:
                    if parsed["safe"] is False or parsed.get("action") == "block":
                        return parsed
                    # If AI says safe, but heuristic detected bare body exposure, override to block
                    if is_risky:
                        return {
                            "safe": False,
                            "action": "block",
                            "violation_type": "nudity_nsfw",
                            "reason": f"Bare body exposure detected ({skin_ratio*100:.1f}% bare body in center)."
                        }
                    return parsed

        except Exception as e:
            err_str = str(e).lower()
            if "safety" in err_str or "blocked" in err_str or "candidate" in err_str or "sex" in err_str:
                return {
                    "safe": False,
                    "action": "block",
                    "violation_type": "nudity_nsfw",
                    "reason": "Explicit adult/sexual content blocked by AI Vision safety filters."
                }
            logger.warning(f"Gemini image moderation exception: {e}")

        # ── 3. Final Fail-Safe: Skin Heuristic Guard ──
        if is_risky:
            return {
                "safe": False,
                "action": "block",
                "violation_type": "nudity_nsfw",
                "reason": f"Bare body exposure detected ({skin_ratio*100:.1f}% bare skin)."
            }

        return {"safe": True, "action": "allow"}

    async def moderate_image_ai(self, image_url_or_base64: str) -> Dict[str, Any]:
        """
        AI Vision Moderation on URL / file path / base64: Reads image bytes and verifies safety.
        """
        if not image_url_or_base64 or not self.initialized:
            return {"safe": True, "action": "allow"}

        if "assets/" in image_url_or_base64 or "default" in image_url_or_base64:
            return {"safe": True, "action": "allow"}

        try:
            image_data: Optional[bytes] = None
            mime_type = "image/jpeg"

            # 1. Base64 encoded image
            if image_url_or_base64.startswith("data:image/"):
                import base64
                header, b64_str = image_url_or_base64.split(",", 1)
                mime_match = re.search(r"data:(image/\w+);base64", header)
                if mime_match:
                    mime_type = mime_match.group(1)
                image_data = base64.b64decode(b64_str)

            # 2. Local community media files or relative /api/community/media/...
            elif "/community/media/" in image_url_or_base64 or "uploads/community" in image_url_or_base64:
                file_name = image_url_or_base64.split("/")[-1].split("?")[0]
                parent_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                local_path = os.path.join(parent_dir, "uploads", "community", file_name)
                tmp_path = os.path.join("/tmp", "community", file_name)

                if os.path.exists(local_path):
                    with open(local_path, "rb") as f:
                        image_data = f.read()
                elif os.path.exists(tmp_path):
                    with open(tmp_path, "rb") as f:
                        image_data = f.read()
                else:
                    from app.services.storage_service import storage_service
                    if storage_service.initialized:
                        try:
                            r2_key = f"community/{file_name}"
                            response = storage_service.s3_client.get_object(Bucket=storage_service.bucket_name, Key=r2_key)
                            image_data = response['Body'].read()
                        except Exception as r2_e:
                            logger.warning(f"R2 fetch warning during moderation: {r2_e}")

                if file_name.endswith(".webp"):
                    mime_type = "image/webp"
                elif file_name.endswith(".png"):
                    mime_type = "image/png"

            # 3. Direct local disk path
            elif os.path.exists(image_url_or_base64):
                with open(image_url_or_base64, "rb") as f:
                    image_data = f.read()
                ext = os.path.splitext(image_url_or_base64)[1].lower()
                if ext == ".png":
                    mime_type = "image/png"
                elif ext == ".webp":
                    mime_type = "image/webp"

            # 4. HTTP / HTTPS URL
            elif image_url_or_base64.startswith("http://") or image_url_or_base64.startswith("https://"):
                import httpx
                async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
                    resp = await client.get(image_url_or_base64)
                    if resp.status_code == 200:
                        image_data = resp.content
                        mime_type = resp.headers.get("content-type", "image/jpeg")

            if image_data:
                return await self.moderate_image_bytes(image_data, mime_type)

            return {"safe": True, "action": "allow"}
        except Exception as e:
            logger.warning(f"Image moderation URL fallback: {e}")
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

import logging
import re
import httpx
from app.config import settings

logger = logging.getLogger(__name__)

GROQ_CANDIDATE_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "groq/compound-mini",
    "groq/compound",
    "qwen/qwen3.6-27b",
]

def clean_llm_text(text: str) -> str:
    """Removes thinking tags, reasoning logs, markdown and unwanted symbols."""
    cleaned = re.sub(r'<think>[\s\S]*?</think>', '', text, flags=re.IGNORECASE)
    cleaned = re.sub(r'^<think>[\s\S]*$', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'^\s*Here\s*\'?s?\s*a?\s*thinking\s*process:[\s\S]*?\n\n', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'^\s*\d+\.\s*Analyze\s+User\s+Input:[\s\S]*?\n\n', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'[*_`#~\[\]\(\)>"]', '', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()

class GroqService:
    def __init__(self):
        self.api_key = settings.GROQ_API_KEY
        self.primary_model = settings.GROQ_CHAT_MODEL or "openai/gpt-oss-120b"
        self.url = "https://api.groq.com/openai/v1/chat/completions"

    async def generate_fast_reply(
        self,
        prompt: str,
        system_prompt: str = "",
        chat_history: list = None,
        max_tokens: int = 350,
        temperature: float = 0.4,
    ) -> str:
        """
        Ultra-fast inference via Groq LPU (~200ms - 400ms).
        Automatically falls back through available candidate models.
        """
        if not self.api_key or len(self.api_key) < 10:
            logger.warning("GROQ_API_KEY is not configured or too short.")
            return ""

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        if chat_history:
            for msg in chat_history[-6:]:
                role = "assistant" if msg.get("role") in ["assistant", "model"] else "user"
                content = msg.get("content", "")
                if content:
                    messages.append({"role": role, "content": content})

        messages.append({"role": "user", "content": prompt})

        # Try primary model first, followed by fallback candidate models
        models_to_try = [self.primary_model] + [m for m in GROQ_CANDIDATE_MODELS if m != self.primary_model]

        for model in models_to_try:
            payload = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens
            }

            try:
                async with httpx.AsyncClient(timeout=3.5) as client:
                    resp = await client.post(self.url, json=payload, headers=headers)
                    if resp.status_code == 200:
                        data = resp.json()
                        choices = data.get("choices", [])
                        if choices:
                            raw_reply = choices[0].get("message", {}).get("content", "")
                            reply = clean_llm_text(raw_reply)
                            if reply and len(reply) > 0:
                                logger.info(f"⚡ Groq ({model}) ultra-fast response ({len(reply)} chars)")
                                return reply
                    else:
                        logger.warning(f"Groq ({model}) returned HTTP {resp.status_code}: {resp.text[:120]}")
            except httpx.TimeoutException:
                logger.warning(f"Groq ({model}) timed out")
            except Exception as e:
                logger.warning(f"Groq ({model}) exception: {e}")

        return ""

groq_service = GroqService()


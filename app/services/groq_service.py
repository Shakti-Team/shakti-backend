import logging
import httpx
from app.config import settings

logger = logging.getLogger(__name__)

class GroqService:
    def __init__(self):
        self.api_key = settings.GROQ_API_KEY
        self.model = settings.GROQ_CHAT_MODEL or "llama-3.3-70b-versatile"
        self.url = "https://api.groq.com/openai/v1/chat/completions"

    async def generate_fast_reply(
        self,
        prompt: str,
        system_prompt: str = "",
        chat_history: list = None,
        max_tokens: int = 150,
        temperature: float = 0.6,
    ) -> str:
        """
        Ultra-fast inference via Groq LLaMA 3.3 70B (~200ms TTFT).
        Designed for spoken conversation with low token latency.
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

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens
        }

        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(self.url, json=payload, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    choices = data.get("choices", [])
                    if choices:
                        reply = choices[0].get("message", {}).get("content", "").strip()
                        logger.info(f"⚡ Groq ultra-fast response generated ({len(reply)} chars)")
                        return reply
                else:
                    logger.warning(f"Groq API returned HTTP {resp.status_code}: {resp.text[:150]}")
        except httpx.TimeoutException:
            logger.error("Groq API timed out (>4s)")
        except Exception as e:
            logger.error(f"Groq API call exception: {e}")

        return ""

groq_service = GroqService()
